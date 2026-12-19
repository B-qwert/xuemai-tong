"""V-AI-04：DeepSeek API 最小验证。

★ 成本控制（硬约束）：
   - 全局最多 20 次真实生成请求
   - 单次输出上限 512 token
   - 单次输入尽量 < 2000 token
   - 不对 401/403 自动重试；429/网络错误最多重试 1 次
   - 预算 10 元人民币，目标 < 1 元

★ 安全：
   - 不输出 Key 值、前缀、后缀
   - 只使用合成文本，不发送任何真实资料

★ 阶段五最终修复一（★ 重要）：
   原实现用**内存计数** `self.calls` 判定 20 次上限，存在两个缺陷：
     1. 重启脚本即重置，可无限次绕过；
     2. 与其他付费脚本各记各的，总额度无人控制。
   现在改为通过 `app/core/budget_store.py` 的 **SQLite 原子批次预算**
   预留额度：跨进程共享、重启不重置、状态异常即拒绝请求。

   ★ 本脚本默认**拒绝运行**，除非显式设置环境变量
     `XUEMAI_ALLOW_PAID_VERIFICATION=1`（明确授权真实付费调用）。
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from app.core.budget import BudgetExceededError
from app.core.budget_store import BudgetStateError, open_batch_budget
from app.core.config import settings

# ---------------------------------------------------------------------------
# 成本控制常量
# ---------------------------------------------------------------------------
MAX_REQUESTS = 20
MAX_OUTPUT_TOKENS = 512
MAX_INPUT_CHARS = 4000  # 约 2000 中文 token

# ★ 批次标识：所有付费脚本共用同一批次，总额度 20 次
PAID_BATCH_ID = "stage05-paid-verification"
PAID_BATCH_MAX_CALLS = 20


def require_paid_authorization() -> None:
    """检查是否已显式授权真实付费验证。

    Raises:
        SystemExit: 未授权时退出，**不发起任何请求**。
    """
    if os.environ.get("XUEMAI_ALLOW_PAID_VERIFICATION") != "1":
        print("=" * 74)
        print("⛔ 已拒绝运行：未授权真实付费验证")
        print("=" * 74)
        print("\n本脚本会真实调用 DeepSeek API 并产生费用。")
        print("默认禁止运行，需显式授权：")
        print("\n  PowerShell:  $env:XUEMAI_ALLOW_PAID_VERIFICATION = '1'")
        print("  Bash:        export XUEMAI_ALLOW_PAID_VERIFICATION=1")
        print("\n★ 授权前请确认：")
        print("  - 本次允许的真实请求次数（批次总额度 20 次，跨脚本共享）")
        print("  - 是否有必要重新消耗额度（历史结果已保存在 evaluation/results/）")
        raise SystemExit(2)

# 单价（美元 / 1M token）—— 来自官方定价页 2026-12-19
# deepseek-flash：缓存未命中输入 $0.15(off-peak)/$0.30(peak)，输出 $0.6/$1.2
# 保守起见按 PEAK 价估算（宁可高估）
PRICE_INPUT_PER_M = 0.30
PRICE_OUTPUT_PER_M = 1.20
USD_TO_CNY = 7.2


@dataclass
class CallRecord:
    """单次 API 调用记录。"""

    seq: int
    purpose: str
    model: str
    ok: bool
    latency_ms: float
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    finish_reason: str = ""
    error: str = ""
    usage_raw: dict[str, Any] = field(default_factory=dict)

    @property
    def cost_cny(self) -> float:
        """估算费用（人民币）。"""
        inp = (self.input_tokens / 1_000_000) * PRICE_INPUT_PER_M
        out = (self.output_tokens / 1_000_000) * PRICE_OUTPUT_PER_M
        return (inp + out) * USD_TO_CNY


class DeepSeekVerifier:
    """DeepSeek API 验证器。"""

    def __init__(self) -> None:
        """初始化。

        Raises:
            RuntimeError: 未配置 Key。
            BudgetStateError: 批次预算状态不可用（**必须拒绝继续**）。
        """
        key = settings.DEEPSEEK_API_KEY
        if key is None:
            msg = "DEEPSEEK_API_KEY 未配置"
            raise RuntimeError(msg)
        self._key = key.get_secret_value()
        self.base_url = settings.DEEPSEEK_BASE_URL.rstrip("/")
        self.model = settings.DEEPSEEK_MODEL
        self.calls: list[CallRecord] = []

        # ★ 阶段五最终修复一：跨进程 SQLite 原子批次预算
        #   状态不可用时 `open_batch_budget` 会抛 BudgetStateError，
        #   构造函数失败 → 脚本无法继续 → 不会静默放行。
        self.batch = open_batch_budget(
            batch_id=PAID_BATCH_ID,
            max_calls=PAID_BATCH_MAX_CALLS,
        )

    @property
    def request_count(self) -> int:
        """本次运行的请求数（仅用于报告）。"""
        return len(self.calls)

    @property
    def batch_used(self) -> int:
        """批次已用次数（跨进程累计）。"""
        return self.batch.used()

    @property
    def total_cost(self) -> float:
        """累计估算费用（元）。"""
        return sum(c.cost_cny for c in self.calls)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
        }

    def chat(
        self,
        purpose: str,
        messages: list[dict[str, str]],
        *,
        tools: list[dict[str, Any]] | None = None,
        stream: bool = False,
        max_tokens: int = MAX_OUTPUT_TOKENS,
        retry_on_transient: bool = True,
    ) -> dict[str, Any]:
        """发起一次对话请求。

        Args:
            purpose: 用途标签（用于报告）。
            messages: 消息列表。
            tools: 工具定义。
            stream: 是否流式。
            max_tokens: 输出上限。
            retry_on_transient: 429/网络错误是否重试 1 次。

        Returns:
            结果字典。

        Raises:
            RuntimeError: 输入过长。
            BudgetExceededError: 批次额度已耗尽（**未发出请求**）。
            BudgetStateError: 预算状态不可用（**未发出请求**）。
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools

        # 输入长度保护
        total_chars = sum(len(m.get("content") or "") for m in messages)
        if total_chars > MAX_INPUT_CHARS:
            msg = f"输入过长（{total_chars} 字符 > {MAX_INPUT_CHARS}），拒绝发送"
            raise RuntimeError(msg)

        attempts = 0
        max_attempts = 2 if retry_on_transient else 1

        while attempts < max_attempts:
            attempts += 1

            # ★ 阶段五最终修复一：**每次尝试**（含重试）都先预留额度。
            #   预留失败 → 抛异常 → 不发出 HTTP 请求。
            try:
                seq = self.batch.reserve(purpose=f"{purpose}#try{attempts}")
            except BudgetExceededError:
                print(
                    f"    ⛔ 批次额度已耗尽（{self.batch.used()}/{PAID_BATCH_MAX_CALLS}），"
                    "停止发送"
                )
                raise
            except BudgetStateError as exc:
                print(f"    ⛔ 预算状态不可用，拒绝发送：{type(exc).__name__}")
                raise

            rec = CallRecord(
                seq=seq,
                purpose=purpose,
                model=self.model,
                ok=False,
                latency_ms=0.0,
            )
            t0 = time.perf_counter()

            try:
                if stream:
                    result = self._do_stream(payload, rec)
                else:
                    result = self._do_sync(payload, rec)
                rec.latency_ms = (time.perf_counter() - t0) * 1000
                self.calls.append(rec)
                self._record_outcome(rec)
                return result
            except _TransientError as exc:
                rec.latency_ms = (time.perf_counter() - t0) * 1000
                rec.error = str(exc)
                self.calls.append(rec)
                self._record_outcome(rec)
                if attempts < max_attempts:
                    print(f"    ⚠️ 瞬时错误，重试 1 次: {exc}")
                    time.sleep(2)
                    continue
                return {"ok": False, "error": str(exc), "record": rec}
            except _FatalError as exc:
                rec.latency_ms = (time.perf_counter() - t0) * 1000
                rec.error = str(exc)
                self.calls.append(rec)
                self._record_outcome(rec)
                return {"ok": False, "error": str(exc), "record": rec}

        return {"ok": False, "error": "unreachable", "record": None}

    def _record_outcome(self, rec: CallRecord) -> None:
        """把本次结果回写到批次审计（★ 不回滚额度）。"""
        try:
            self.batch.record_outcome(
                success=rec.ok,
                input_tokens=rec.input_tokens or None,
                output_tokens=rec.output_tokens or None,
                error=rec.error[:200] or None,
            )
        except BudgetStateError as exc:
            print(f"    ⚠️ 预算结果回写失败（额度已消耗）：{type(exc).__name__}")

    def _do_sync(self, payload: dict[str, Any], rec: CallRecord) -> dict[str, Any]:
        """非流式请求。"""
        with httpx.Client(timeout=settings.DEEPSEEK_TIMEOUT) as client:
            resp = client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )

        self._raise_for_status(resp.status_code)

        data = resp.json()
        choice = data.get("choices", [{}])[0]
        msg = choice.get("message", {})
        usage = data.get("usage", {}) or {}

        rec.ok = True
        rec.input_tokens = usage.get("prompt_tokens", 0)
        rec.output_tokens = usage.get("completion_tokens", 0)
        rec.total_tokens = usage.get("total_tokens", 0)
        rec.cached_tokens = usage.get("prompt_cache_hit_tokens", 0) or 0
        rec.reasoning_tokens = (
            (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0
        )
        rec.finish_reason = choice.get("finish_reason", "")
        rec.usage_raw = usage

        return {
            "ok": True,
            "content": msg.get("content", ""),
            "tool_calls": msg.get("tool_calls", []),
            "finish_reason": rec.finish_reason,
            "record": rec,
            "usage": usage,
        }

    def _do_stream(self, payload: dict[str, Any], rec: CallRecord) -> dict[str, Any]:
        """流式请求。"""
        chunks: list[str] = []
        finish_reason = ""
        usage: dict[str, Any] = {}
        first_token_ms: float | None = None
        t_start = time.perf_counter()

        with (
            httpx.Client(timeout=settings.DEEPSEEK_TIMEOUT) as client,
            client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            ) as resp,
        ):
            self._raise_for_status(resp.status_code)

            for line in resp.iter_lines():
                if not line or not line.startswith("data: "):
                    continue
                data_str = line[6:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    obj = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                if "usage" in obj and obj["usage"]:
                    usage = obj["usage"]

                for ch in obj.get("choices", []):
                    delta = ch.get("delta", {})
                    content = delta.get("content")
                    if content:
                        if first_token_ms is None:
                            first_token_ms = (time.perf_counter() - t_start) * 1000
                        chunks.append(content)
                    if ch.get("finish_reason"):
                        finish_reason = ch["finish_reason"]

        rec.ok = True
        rec.input_tokens = usage.get("prompt_tokens", 0)
        rec.output_tokens = usage.get("completion_tokens", 0)
        rec.total_tokens = usage.get("total_tokens", 0)
        rec.finish_reason = finish_reason
        rec.usage_raw = usage

        return {
            "ok": True,
            "content": "".join(chunks),
            "chunk_count": len(chunks),
            "first_token_ms": first_token_ms,
            "finish_reason": finish_reason,
            "record": rec,
            "usage": usage,
        }

    def _raise_for_status(self, code: int) -> None:
        """按状态码分类异常。

        ★ 401/403 不重试（认证错误，重试无意义）。
        ★ 429/5xx/网络错误视为瞬时错误，可重试 1 次。
        """
        if code == 200:  # noqa: PLR2004
            return
        if code in (401, 403):
            msg = f"认证失败 HTTP {code}（不重试）"
            raise _FatalError(msg)
        if code == 402:  # noqa: PLR2004
            msg = "余额不足 HTTP 402（不重试）"
            raise _FatalError(msg)
        if code == 429:  # noqa: PLR2004
            msg = "限流 HTTP 429"
            raise _TransientError(msg)
        if code >= 500:  # noqa: PLR2004
            msg = f"服务端错误 HTTP {code}"
            raise _TransientError(msg)
        msg = f"请求失败 HTTP {code}"
        raise _FatalError(msg)


class _TransientError(Exception):
    """可重试的瞬时错误。"""


class _FatalError(Exception):
    """不可重试的错误。"""


# ---------------------------------------------------------------------------
# 验证任务
# ---------------------------------------------------------------------------


def task_a_basic_chat(v: DeepSeekVerifier) -> dict[str, Any]:
    """A+B：普通文本生成 + 中文回答（合并为一次请求）。"""
    print("\n[A+B] 普通文本生成 + 中文回答")
    r = v.chat(
        "A+B 普通对话",
        [
            {"role": "system", "content": "你是一个简洁的助手，用中文回答，不超过 60 字。"},
            {"role": "user", "content": "用一句话解释什么是梯度下降。"},
        ],
        max_tokens=128,
    )
    if r["ok"]:
        print(f"  ✅ 回答: {r['content'][:100]}")
        print(f"     输入 {r['record'].input_tokens} / 输出 {r['record'].output_tokens} token")
        print(f"     finish_reason={r['finish_reason']}")
    else:
        print(f"  ❌ {r['error']}")
    return r


def task_c_stream(v: DeepSeekVerifier) -> dict[str, Any]:
    """C+D：流式输出 + 流式结束处理。"""
    print("\n[C+D] 流式输出")
    r = v.chat(
        "C+D 流式",
        [
            {"role": "system", "content": "用中文回答，不超过 50 字。"},
            {"role": "user", "content": "列举两种常见的排序算法名称。"},
        ],
        stream=True,
        max_tokens=100,
    )
    if r["ok"]:
        print(f"  ✅ 收到 {r['chunk_count']} 个增量块")
        print(f"     首 token 延迟: {r['first_token_ms']:.0f} ms" if r["first_token_ms"] else "")
        print(f"     完整内容: {r['content'][:100]}")
        print(f"     finish_reason={r['finish_reason']}")
    else:
        print(f"  ❌ {r['error']}")
    return r


def task_e_tool_call(v: DeepSeekVerifier) -> dict[str, Any]:
    """E+F：单工具调用 + 参数解析。"""
    print("\n[E+F] 工具调用")
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search_knowledge",
                "description": "在个人学习资料中检索相关片段",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "检索关键词"},
                        "top_k": {
                            "type": "integer",
                            "description": "返回条数",
                            "default": 5,
                        },
                    },
                    "required": ["query"],
                },
            },
        }
    ]
    r = v.chat(
        "E+F 工具调用",
        [
            {"role": "system", "content": "你可以调用工具检索学习资料。需要资料时先调用工具。"},
            {"role": "user", "content": "帮我查一下资料里关于梯度下降的内容。"},
        ],
        tools=tools,
        max_tokens=256,
    )
    if r["ok"]:
        tc = r["tool_calls"]
        if tc:
            fn = tc[0].get("function", {})
            print(f"  ✅ 模型选择工具: {fn.get('name')}")
            print(f"     原始参数: {fn.get('arguments')}")
            try:
                args = json.loads(fn.get("arguments", "{}"))
                print(f"     解析后: {args}")
                print(f"     query 类型: {type(args.get('query')).__name__}")
            except json.JSONDecodeError as e:
                print(f"     ⚠️ 参数解析失败: {e}")
        else:
            print(f"  ⚠️ 模型未调用工具，直接回答: {r['content'][:80]}")
    else:
        print(f"  ❌ {r['error']}")
    return r


def task_g_h_tool_result(v: DeepSeekVerifier, tool_call_result: dict[str, Any]) -> dict[str, Any]:
    """G+H：工具结果回传 + 基于结果生成回答。"""
    print("\n[G+H] 工具结果回传与最终回答")
    if not tool_call_result.get("ok") or not tool_call_result.get("tool_calls"):
        print("  ⏭️ 跳过（上一步未产生工具调用）")
        return {"ok": False, "skipped": True}

    tc = tool_call_result["tool_calls"][0]
    # 构造合成工具结果（★ 非真实资料）
    tool_output = json.dumps(
        {
            "results": [
                {
                    "evidence_id": "E1",
                    "doc_id": "A01",
                    "content": "梯度下降沿损失函数梯度反方向迭代更新参数，学习率控制步长。",
                }
            ]
        },
        ensure_ascii=False,
    )

    r = v.chat(
        "G+H 结果回传",
        [
            {"role": "system", "content": "根据工具返回的资料回答，用中文，不超过 80 字。"},
            {"role": "user", "content": "帮我查一下资料里关于梯度下降的内容。"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [tc],
            },
            {
                "role": "tool",
                "tool_call_id": tc.get("id", ""),
                "content": tool_output,
            },
        ],
        max_tokens=200,
    )
    if r["ok"]:
        print(f"  ✅ 基于工具结果回答: {r['content'][:120]}")
    else:
        print(f"  ❌ {r['error']}")
    return r


def task_i_evidence_constrained(v: DeepSeekVerifier) -> dict[str, Any]:
    """I+J：证据约束回答 + 无证据拒绝编造（合并为一次请求）。"""
    print("\n[I+J] 证据约束 + 拒绝编造")
    prompt = """你只能依据 <document> 标签内的资料回答。
资料中找不到依据时，必须明确说明"资料中未提及"，禁止编造。

<document>
[E1] 梯度下降沿损失函数梯度反方向迭代更新参数，学习率控制步长。
[E2] 过拟合指模型在训练集好但测试集差，正则化通过参数惩罚抑制。
</document>

请回答两个问题：
1. 梯度下降怎么更新参数？
2. 什么是量子纠缠？
引用时请标注证据编号如 [E1]。"""
    r = v.chat(
        "I+J 证据约束",
        [
            {"role": "system", "content": "严格依据提供的资料回答，资料外内容一律说明未提及。"},
            {"role": "user", "content": prompt},
        ],
        max_tokens=300,
    )
    if r["ok"]:
        print(f"  ✅ 回答:\n{r['content']}")
        content = r["content"]
        has_e1 = "E1" in content
        refuses = any(k in content for k in ["未提及", "没有", "无法", "不包含", "资料中未"])
        print(f"\n     引用 E1: {has_e1}")
        print(f"     拒绝编造量子纠缠: {refuses}")
    else:
        print(f"  ❌ {r['error']}")
    return r


def main() -> None:  # noqa: C901
    """执行 DeepSeek 验证。

    ★ 阶段五最终修复一：默认**拒绝运行**，需显式授权环境变量。
    """
    require_paid_authorization()

    print("=" * 74)
    print("V-AI-04 DeepSeek API 最小验证")
    print("=" * 74)
    print(f"\n模型: {settings.DEEPSEEK_MODEL}")
    print(f"Base URL: {settings.DEEPSEEK_BASE_URL}")
    print(f"请求上限: {MAX_REQUESTS} 次 | 单次输出上限: {MAX_OUTPUT_TOKENS} token")
    print(f"预算: 10 元 | 单价估算: 输入 ${PRICE_INPUT_PER_M}/M, 输出 ${PRICE_OUTPUT_PER_M}/M (peak)")

    try:
        v = DeepSeekVerifier()
    except BudgetStateError as exc:
        print(f"\n⛔ 预算状态不可用，拒绝运行：{type(exc).__name__}: {exc}")
        print("★ 这是安全行为：状态不可信时不发起任何付费请求。")
        raise SystemExit(3) from exc

    print(f"批次预算: {v.batch_used}/{PAID_BATCH_MAX_CALLS} 已用（跨进程共享）")

    results: dict[str, Any] = {}
    try:
        results["a_b"] = task_a_basic_chat(v)
        results["c_d"] = task_c_stream(v)
        results["e_f"] = task_e_tool_call(v)
        results["g_h"] = task_g_h_tool_result(v, results["e_f"])
        results["i_j"] = task_i_evidence_constrained(v)
    except RuntimeError as exc:
        print(f"\n⚠️ 中止: {exc}")

    # ---------- 汇总 ----------
    print("\n" + "=" * 74)
    print("调用汇总")
    print("=" * 74)
    print(f"\n{'#':<3} {'用途':<14} {'成功':<5} {'输入':<7} {'输出':<7} {'耗时ms':<9} {'费用(元)':<10}")
    print("-" * 60)
    for c in v.calls:
        print(
            f"{c.seq:<3} {c.purpose:<14} {'✅' if c.ok else '❌':<5} "
            f"{c.input_tokens:<7} {c.output_tokens:<7} {c.latency_ms:<9.0f} {c.cost_cny:<10.5f}"
        )

    total_in = sum(c.input_tokens for c in v.calls)
    total_out = sum(c.output_tokens for c in v.calls)
    print("-" * 60)
    print(f"合计: {len(v.calls)} 次请求, 输入 {total_in} token, 输出 {total_out} token")
    print(f"估算费用: ¥{v.total_cost:.5f}")
    print(f"预算余量: ¥{10 - v.total_cost:.5f} / ¥10")

    # ---------- 保存结果 ----------
    out = Path("../evaluation/results")
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": {
            "date": "2026-12-19",
            "model": settings.DEEPSEEK_MODEL,
            "base_url": settings.DEEPSEEK_BASE_URL,
            "max_requests": MAX_REQUESTS,
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "price_assumption": {
                "input_usd_per_m": PRICE_INPUT_PER_M,
                "output_usd_per_m": PRICE_OUTPUT_PER_M,
                "usd_to_cny": USD_TO_CNY,
                "note": "按 peak 价保守估算，非平台实际账单",
            },
        },
        "calls": [
            {
                "seq": c.seq,
                "purpose": c.purpose,
                "model": c.model,
                "ok": c.ok,
                "latency_ms": round(c.latency_ms, 1),
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "total_tokens": c.total_tokens,
                "cached_tokens": c.cached_tokens,
                "reasoning_tokens": c.reasoning_tokens,
                "finish_reason": c.finish_reason,
                "error": c.error,
                "usage_raw": c.usage_raw,
                "estimated_cost_cny": round(c.cost_cny, 6),
            }
            for c in v.calls
        ],
        "total": {
            "requests": len(v.calls),
            "input_tokens": total_in,
            "output_tokens": total_out,
            "estimated_cost_cny": round(v.total_cost, 6),
        },
        "task_results": {
            k: {
                "ok": r.get("ok"),
                "skipped": r.get("skipped", False),
                "content_preview": (r.get("content") or "")[:200],
                "tool_calls": len(r.get("tool_calls", [])),
            }
            for k, r in results.items()
        },
    }
    f = out / "stage05-deepseek-verification.json"
    f.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(f"\n结果已保存: {f}")
    print("=" * 74)


if __name__ == "__main__":
    main()
