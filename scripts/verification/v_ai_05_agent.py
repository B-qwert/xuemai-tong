"""V-AI-05：LangGraph 最小智能体验证。

★ 三类问题验证动态工具选择：
   1. 普通概念查询 → 期望 search_knowledge
   2. 跨课程关联查询 → 期望 trace_knowledge
   3. 来源定位查询 → 期望 locate_source

★ 区分「模型自主选择」与「规则路由」：本实验通过检查轨迹中的
  `by="model"` 标记确认工具由模型选择，而非硬编码。

★ 阶段五最终修复一（★ 重要）：
   原实现调用 `run_agent()` 时**未传批次预算**，每个脚本各自从 0 计数，
   导致"重跑脚本即重置额度"。现在显式接入与 v_ai_04 / v_ai_e2e 共享的
   **SQLite 原子批次预算**，同时保留任务预算。

   ★ 本脚本默认**拒绝运行**，需显式设置
     `XUEMAI_ALLOW_PAID_VERIFICATION=1`。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from app.agent.minimal_agent import (
    MAX_LLM_CALLS,
    MAX_TOOL_CALLS,
    SYNTHETIC_EVIDENCE,
    ToolRegistry,
    run_agent,
)
from app.core.budget import BudgetExceededError, TaskBudget
from app.core.budget_store import BudgetStateError, open_batch_budget

# ★ 与 v_ai_04 / v_ai_e2e 共用同一批次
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

CASES = [
    {
        "id": "T1",
        "type": "普通概念查询",
        "question": "梯度下降是怎么更新参数的？",
        "expect_tool": "search_knowledge",
    },
    {
        "id": "T2",
        "type": "跨课程关联查询",
        "question": "梯度这个概念和向量有什么关系？",
        "expect_tool": "trace_knowledge",
    },
    {
        "id": "T3",
        "type": "来源定位查询",
        "question": "证据 E1 来自哪份文档第几页？",
        "expect_tool": "locate_source",
    },
]


def main() -> None:  # noqa: C901
    """执行验证。

    ★ 阶段五最终修复一：默认**拒绝运行**，需显式授权环境变量。
    """
    require_paid_authorization()

    print("=" * 74)
    print("V-AI-05 LangGraph 最小智能体验证")
    print("=" * 74)
    print(f"\n预算: LLM≤{MAX_LLM_CALLS} 次, 工具≤{MAX_TOOL_CALLS} 次")
    print(f"证据库: {len(SYNTHETIC_EVIDENCE)} 条合成证据")

    # ★ 阶段五最终修复一：接入共享批次预算（跨进程 SQLite 原子计数）
    try:
        batch = open_batch_budget(
            batch_id=PAID_BATCH_ID,
            max_calls=PAID_BATCH_MAX_CALLS,
        )
        used = batch.used()
    except BudgetStateError as exc:
        print(f"\n⛔ 预算状态不可用，拒绝运行：{type(exc).__name__}: {exc}")
        print("★ 这是安全行为：状态不可信时不发起任何付费请求。")
        raise SystemExit(3) from exc

    print(f"批次预算: {used}/{PAID_BATCH_MAX_CALLS} 已用（跨进程共享）")

    registry = ToolRegistry()
    print("准备检索索引...")
    registry.prepare()
    print("  ✅ 完成")

    results = []
    for case in CASES:
        print("\n" + "-" * 74)
        print(f"[{case['id']}] {case['type']}")
        print(f"  问题: {case['question']}")
        print(f"  期望工具: {case['expect_tool']}")

        try:
            # ★ 每个案例使用独立任务预算，但共享同一批次预算
            state = run_agent(
                case["question"],
                registry,
                TaskBudget(),
                batch_budget=batch,
            )
        except BudgetExceededError as exc:
            print(f"  ⛔ 批次预算耗尽，停止: {exc}")
            results.append({"case": case, "error": f"budget_exceeded: {exc}"})
            break
        except Exception as exc:  # noqa: BLE001
            print(f"  ❌ 执行异常: {type(exc).__name__}: {exc}")
            results.append({"case": case, "error": str(exc)})
            continue

        selected = state.get("selected_tool", "")
        match = selected == case["expect_tool"]
        print(f"  实际工具: {selected or '(未调用)'}  {'✅ 匹配' if match else '⚠️ 不匹配'}")
        print(f"  状态: {state.get('status')}")
        print(f"  LLM 调用: {state.get('llm_call_count', 0)} 次")
        print(f"  工具调用: {state.get('tool_call_count', 0)} 次")
        print(f"  证据数: {len(state.get('retrieved_evidence', []))}")
        print(f"  引用: {state.get('citations', [])}")
        print(f"  回答: {(state.get('final_answer') or '')[:150]}")

        print("\n  执行轨迹:")
        for ev in state.get("execution_trace", []):
            detail = {k: v for k, v in ev.items() if k not in ("seq", "event", "elapsed_ms")}
            print(f"    {ev['seq']}. [{ev['elapsed_ms']}ms] {ev['event']}  {detail}")

        results.append(
            {
                "case": case,
                "selected_tool": selected,
                "tool_match": match,
                "status": state.get("status"),
                "llm_calls": state.get("llm_call_count", 0),
                "tool_calls": state.get("tool_call_count", 0),
                "evidence_count": len(state.get("retrieved_evidence", [])),
                "citations": state.get("citations", []),
                "answer": state.get("final_answer", ""),
                "trace": state.get("execution_trace", []),
                "error": state.get("error", ""),
            }
        )

    # ---------- 汇总 ----------
    print("\n" + "=" * 74)
    print("汇总")
    print("=" * 74)
    print(f"\n{'案例':<5} {'类型':<12} {'期望工具':<18} {'实际工具':<18} {'匹配':<5} {'LLM':<4} {'工具':<4}")
    print("-" * 70)
    for r in results:
        if "error" in r and "case" in r and "selected_tool" not in r:
            print(f"{r['case']['id']:<5} {r['case']['type']:<12} 执行异常")
            continue
        print(
            f"{r['case']['id']:<5} {r['case']['type']:<12} {r['case']['expect_tool']:<18} "
            f"{r['selected_tool'] or '-':<18} {'✅' if r['tool_match'] else '⚠️':<5} "
            f"{r['llm_calls']:<4} {r['tool_calls']:<4}"
        )

    matched = sum(1 for r in results if r.get("tool_match"))
    print(f"\n工具选择匹配: {matched}/{len(CASES)}")

    total_llm = sum(r.get("llm_calls", 0) for r in results)
    print(f"总 LLM 调用: {total_llm} 次（预算上限 20 次真实请求）")
    print("\n★ 说明：轨迹中 tool_selected 事件的 by='model' 表示工具由模型自主选择，")
    print("  不是规则路由。若为规则路由，本实验会标注 by='rule'。")

    # ---------- 保存 ----------
    out = Path("../evaluation/results")
    out.mkdir(parents=True, exist_ok=True)
    f = out / "stage05-agent-verification.json"
    f.write_text(
        json.dumps(
            {
                "meta": {
                    "date": "2026-12-19",
                    "max_llm_calls": MAX_LLM_CALLS,
                    "max_tool_calls": MAX_TOOL_CALLS,
                    "evidence_count": len(SYNTHETIC_EVIDENCE),
                    "note": "技术验证原型，trace_knowledge 使用预设合成关系",
                },
                "tool_selection_matched": matched,
                "total_cases": len(CASES),
                "total_llm_calls": total_llm,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    print(f"\n结果已保存: {f}")
    print("=" * 74)


if __name__ == "__main__":
    main()
