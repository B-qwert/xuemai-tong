# 阶段六 · 队长接口协调与集成准备交接文档

> 日期：2026-12-20
> 分支：`feature/leader-core-backend`
> HEAD：`1a02b01a54da22e1674bbc824d57f57fd40551b8`
> 性质：**只读核对 + 交接文档**，未修改任何业务代码、契约、Mock、依赖或其他成员文件
> 依据：源码逐行核对 + 运行时 `app.openapi()` 导出 + 临时库实测

---

## 0. 必须先读：两项成果缺失的事实

### 0.1 成员 B 的实现不在本仓库

核对结果（`git ls-tree`、`git ls-files --others`、全分支扫描）：

| B 声称的文件 | 实际状态 |
| --- | --- |
| `app/parsers/base.py` | ❌ **不存在** |
| `app/parsers/pdf_parser.py` | ❌ **不存在** |
| `app/parsers/docx_parser.py` | ❌ **不存在** |
| `app/parsers/markdown_parser.py` | ❌ **不存在** |
| `app/parsers/text_parser.py` | ❌ **不存在** |
| `app/parsers/registry.py` | ❌ **不存在** |
| `app/parsers/cleaner.py` | ❌ **不存在** |
| `app/parsers/versioning.py` | ❌ **不存在** |
| `app/rag/chunking/chunker.py` | ❌ **不存在** |

**实际存在**：
```
backend/app/parsers/__init__.py          21 字节（空模块）
backend/app/rag/chunking/__init__.py     空模块
```

**已核对范围**：
- 当前工作区（含未跟踪文件）
- 本地分支 `develop` / `main` / `feature/leader-ai-verification`
- 远程分支 `origin/develop` / `origin/main` / `origin/feature/leader-ai-verification`
- Git 历史（`git log --all`）
- 工作树（`git worktree list` 仅 1 个）

**结论**：B 的 9 个文件、107 项测试、10 份合成资料、40 题评估草案**均未进入本仓库**。

### 0.2 成员 C 的实现与声称严重不符

| C 声称 | 实际 |
| --- | --- |
| React 前端工作台 | ⚠️ 存在，但是**阶段四骨架**（16 个源文件） |
| 业务页面 | ❌ `LibraryPage`/`ChatPage`/`GraphPage` 均为 **22 行占位页**，只渲染"计划功能"列表 |
| Axios REST | ⚠️ 仅 `fetchHealth` 一个 API 函数 |
| Fetch SSE | ❌ **不存在**（无 `api/sse.ts`） |
| Zustand | ⚠️ 仅 `healthStore`（44 行） |
| PDF.js | ❌ **源码中无任何引用**（依赖已装但未使用） |
| Cytoscape | ❌ **源码中无任何引用**（依赖已装但未使用） |
| 引用及时间线 | ❌ 不存在 |
| 97 项 Vitest | ❌ 实际 **13 项** |
| 5 项 Playwright | ❌ **无 Playwright 配置**（`playwright.config.ts` 不存在，无 e2e 目录） |

**实测证据**：
```
frontend/src 下 .ts/.tsx 共 16 个文件
frontend/tests 下仅 app.test.tsx(143 行) + setup.ts
tests/app.test.tsx 中 it/test( 计数 = 13
playwright.config.ts 不存在
```

### 0.3 本轮的核对策略（已获队长确认）

按队长指示：「先交付其余 9 项，B 相关项标注"待源码到位"」。

因此本文档：
- **第 1–3、6–12 项**：基于队长侧真实源码完整核对，结论可立即使用
- **第 4、5 项**：给出队长侧**现状**与**适配器要求**，B 的具体实现细节标注为"待源码到位"

---

## 1. 真实解析端口源码级定义

**文件**：`backend/app/services/parsing_port.py`（193 行，已存在且完整）

### 1.1 数据结构（含默认值）

```python
@dataclass(frozen=True)
class ParsedParagraph:
    text: str                        # 无默认值，必填
    page_no: int | None              # 无默认值，必填（可为 None）
    section_path: str | None         # 无默认值，必填（可为 None）
    para_index: int                  # 无默认值，必填
    is_atomic: bool = False          # ★ 默认 False
```

```python
@dataclass(frozen=True)
class ParsedDocument:
    paragraphs: list[ParsedParagraph] = field(default_factory=list)   # ★ 默认空列表
    page_count: int | None = None                                      # ★ 默认 None
    parser_version: str = "unknown"                                    # ★ 默认 "unknown"
    char_count: int = 0                                                # ★ 默认 0
    warnings: list[str] = field(default_factory=list)                  # ★ 默认空列表

    @property
    def is_empty(self) -> bool:
        return not any(paragraph.text.strip() for paragraph in self.paragraphs)
```

**关键细节**（源码核对）：
- 两个 dataclass 都是 `frozen=True`（不可变）
- `ParsedParagraph` 的 `page_no` / `section_path` / `para_index` **无默认值**，构造时必须显式传入
- `ParsedDocument.warnings` 字段在 `parsing_port.py` 中存在，但**在 `docs/contracts/parser-interface.md` 的旧描述中可能未提及**（需 B 确认是否输出）

### 1.2 协议定义

```python
@runtime_checkable
class DocumentParserPort(Protocol):
    @property
    def version(self) -> str: ...

    def parse(self, source_path: Path, *, ext: str) -> ParsedDocument: ...
```

**注意**：
- `version` 是 **property**，不是普通方法
- `parse` 的 `ext` 是**关键字参数**（`*` 后），调用必须写 `parse(path, ext="pdf")`
- `@runtime_checkable` 允许 `isinstance(parser, DocumentParserPort)` 检查

### 1.3 占位实现

```python
class NullParserAdapter:
    version = "unimplemented-null-parser"      # 类属性，非 property

    def parse(self, source_path: Path, *, ext: str) -> ParsedDocument:
        logger.warning("调用了解析器占位实现（ext=%s）...", ext)
        raise ParserUnavailableError(
            "文档解析模块尚未就绪，请稍后重试",
            details={"ext": ext, "adapter": "null"},
        )
```

### 1.4 自动发现机制（★ 第 6 项核对结果）

```python
def get_parser_adapter() -> DocumentParserPort:
    try:
        from app.parsers.registry import get_parser
    except (ImportError, AttributeError):
        return NullParserAdapter()
    try:
        parser = get_parser()
    except Exception:
        logger.exception("解析器注册表初始化失败，降级为未实现占位")
        return NullParserAdapter()
    return parser
```

**★ 第 6 项：会不会把真实初始化故障误判为"模块未实现"？**

| 场景 | 当前行为 | 是否误判 |
| --- | --- | --- |
| `registry.py` 不存在 | `ImportError` → `NullParserAdapter` | ✅ 正确（确实未实现） |
| `registry.py` 存在但 `get_parser` 不存在 | `AttributeError` → `NullParserAdapter` | ⚠️ **可能误判**（模块在但接口错） |
| `registry.py` 导入时抛 `SyntaxError` | **未捕获** → 向上传播 | ✅ 正确（应显式报错） |
| `registry.py` 导入时抛 `RuntimeError` | **未捕获** → 向上传播 | ✅ 正确 |
| `get_parser()` 内部抛任意异常 | 捕获所有 `Exception` → `NullParserAdapter` + `logger.exception` | ⚠️ **会误判为未实现** |
| `get_parser()` 返回 `None` | 不检查，直接返回 `None` | ❌ **缺陷**：返回 None 后调用方 `.parse()` 会 `AttributeError` |
| `get_parser()` 返回不满足协议的对象 | 不检查 | ❌ **缺陷**：无 `isinstance` 校验 |

**已确认缺陷（2 个）**：

| # | 缺陷 | 后果 | 严重度 |
| --- | --- | --- | --- |
| **P-1** | `get_parser()` 返回 `None` 或不符合协议的对象时无校验 | 调用方拿到的不是 `DocumentParserPort`，`.parse()` 崩溃或行为未定义 | 中 |
| **P-2** | `get_parser()` 内部真实故障被 `except Exception` 吞掉，降级为"未实现" | 日志有 `logger.exception`，但**调用方无法区分**"未实现"与"初始化失败"——两者都抛 `PARSER_UNAVAILABLE`(501) | 中 |

**P-2 的具体风险**：B 的实现若有 bug（如缺少依赖、配置错误），运维看到的错误是
`PARSER_UNAVAILABLE`（"模块尚未就绪"），会误导排查方向。

**最小修复建议**（不实施，待授权）：
```python
def get_parser_adapter() -> DocumentParserPort:
    try:
        from app.parsers.registry import get_parser
    except (ImportError, AttributeError):
        return NullParserAdapter()
    try:
        parser = get_parser()
    except Exception as exc:
        logger.exception("解析器注册表初始化失败")
        raise ParserInitializationError(...) from exc   # ← 新增独立异常，不降级
    if parser is None or not isinstance(parser, DocumentParserPort):
        raise ParserInitializationError(...)            # ← 校验
    return parser
```

### 1.5 调用链（★ 第 2 项核对结果）

**实测结论：`parsing_port` 在生产代码中零引用。**

```
$ grep -r "parsing_port\|get_parser_adapter\|NullParserAdapter" app/ --include="*.py"
（除 parsing_port.py 自身外，无任何匹配）

$ grep -r "parsing_port" tests/ --include="*.py"
tests/unit/test_utils_and_ports.py:256,264,270,275,277,279,282,287   ← 仅测试引用
```

**完整调用链现状**：

```
POST /documents/upload
  └─ document_service.upload_document()
       ├─ save_upload()                    ← 真实落盘
       ├─ Document / DocumentVersion 入库
       └─ task_service.enqueue_ingest_task()  ← 创建 queued 任务
            └─ （无后续执行者）

【断裂点】没有 worker 调用 get_parser_adapter()
```

**`task_service` 的实际能力**（源码核对）：
- `enqueue_ingest_task()` — 创建任务
- `start_task()` — queued → running
- `update_progress()` — 更新 progress/stage
- `succeed_task()` — running → succeeded
- `fail_task()` — → failed
- `cancel_task()` / `cancel_active_tasks()`
- `retry_task()` — 新建任务，attempt+1
- `recover_interrupted_tasks()` — 重启恢复
- `_cleanup_version_chunks()` — **删除** chunks（不生成）

**没有任何函数调用解析器或分块器。**

### 1.6 异常映射

| 异常类 | `code` | `http_status` | 定义位置 |
| --- | --- | --- | --- |
| `ParserUnavailableError` | `PARSER_UNAVAILABLE` | **501** | `parsing_port.py` |
| `ParseError` | `INTERNAL_ERROR` | **422** | `core/exceptions.py` |
| `EncryptedDocumentError` | `PARSE_ENCRYPTED` | 422 | 继承 `ParseError` |
| `NoTextLayerError` | `PARSE_NO_TEXT_LAYER` | 422 | 继承 `ParseError` |
| `EncodingError` | `PARSE_ENCODING_ERROR` | 422 | 继承 `ParseError` |

**注意**：`ParseError` 的 `code` 是 `INTERNAL_ERROR`（不是 `PARSE_FAILED`），
因为它在 `core/exceptions.py` 中未覆盖 `code`，继承自 `AppError` 的默认值。
**这是一个潜在的语义问题**：422 状态 + `INTERNAL_ERROR` 码，前端难以区分"解析失败"与"服务端内部错误"。

---

## 2. 解析结果 → 数据库的转换（★ 第 3 项）

### 2.1 目标表结构（`chunks`，真实源码）

```python
class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)         # ★ 全局主键
    user_id: Mapped[str] = mapped_column(String(36), FK users.id RESTRICT, nullable=False)
    version_id: Mapped[str] = mapped_column(String(36), FK document_versions.id CASCADE, nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String(200), FK chunks.id CASCADE, nullable=True)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_type: Mapped[str] = mapped_column(String(10), default="child")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    para_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    para_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(String(200), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    char_offset_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_offset_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = iso_now_column()

    __table_args__ = (
        UniqueConstraint("version_id", "chunk_index", name="ux_chunks_version_index"),
        enum_check("ck_chunks_chunk_type", "chunk_type", ("parent", "child")),
        CheckConstraint("chunk_index >= 0", name="ck_chunks_index"),
        CheckConstraint("char_count >= 0", name="ck_chunks_char_count"),
        CheckConstraint(   # ★ 父块 parent_id 必须 NULL，子块必须非 NULL
            "(chunk_type = 'parent' AND parent_id IS NULL) "
            "OR (chunk_type = 'child' AND parent_id IS NOT NULL)",
            name="ck_chunks_parent_consistency",
        ),
        Index("ix_chunks_parent", "parent_id"),
        Index("ix_chunks_version_type", "version_id", "chunk_type"),
        Index("ix_chunks_hash", "content_hash"),
        Index("ix_chunks_user", "user_id"),
    )
```

### 2.2 字段映射（`ParsedParagraph` → `Chunk`）

| `Chunk` 字段 | 来源 | 说明 |
| --- | --- | --- |
| `id` | `make_chunk_id(version_id, chunk_index, chunk_type)` | 确定性生成（见 §3） |
| `user_id` | 上传者 | 冗余列，检索必需 |
| `version_id` | 当前版本 | — |
| `parent_id` | 父块的 `id`（子块） / `None`（父块） | 受 CHECK 约束 |
| `chunk_index` | 全局递增序号 | 版本内唯一 |
| `chunk_type` | `'parent'` / `'child'` | — |
| `content` | 切分后的文本 | — |
| `char_count` | `len(content)` | — |
| `page_start` / `page_end` | `ParsedParagraph.page_no` 聚合 | 块的起止页 |
| `para_start` / `para_end` | `ParsedParagraph.para_index` 聚合 | 块的起止段 |
| `section_path` | `ParsedParagraph.section_path` | — |
| `content_hash` | `sha256(content)` | 近重复检测 |
| `char_offset_start` / `_end` | 清洗后全文偏移 | ★ **当前无来源**（见 §2.3） |

### 2.3 当前尚未实现的环节（完整清单）

| # | 环节 | 状态 | 缺口 |
| --- | --- | --- | --- |
| 1 | **任务执行器（worker）** | ❌ **完全不存在** | 没有代码从 `queued` 任务取出并执行 |
| 2 | **调用解析器** | ❌ **零引用** | `get_parser_adapter()` 无调用方 |
| 3 | **清洗（cleaner）** | ❌ 不存在 | B 声称有 `cleaner.py`，仓库中无 |
| 4 | **分块（chunker）** | ❌ 不存在 | B 声称有 `chunker.py`，仓库中无 |
| 5 | **`ParsedParagraph` → `Chunk` 转换** | ❌ 不存在 | 无任何转换代码 |
| 6 | **`char_offset_start/end` 填充** | ❌ 无来源 | 需要 cleaner 的 `offset_map`（B 声称支持） |
| 7 | **`content_hash` 计算** | ❌ 无代码 | 需在写入时计算 |
| 8 | **`chunk_count` / `parent_chunk_count` 回填** | ❌ 无代码 | 版本就绪后需更新 |
| 9 | **向量化（embedding）** | ❌ 未接入 | `OllamaEmbeddingProvider` 存在但无业务调用 |
| 10 | **ChromaDB 写入** | ❌ 未接入 | — |
| 11 | **任务状态推进** | ⚠️ 有 API 但无调用 | `start_task`/`succeed_task` 等无调用方 |

**结论**：**从"文件已落盘"到"块可检索"的整条流水线尚未实现**，只有两端（上传落盘、状态机 API）。

### 2.4 端到端影响（如实说明）

当前上传后的真实行为：
1. 文件落盘 ✅
2. `documents` / `document_versions` 入库（`status='pending'`）✅
3. `processing_tasks` 创建（`status='queued'`）✅
4. **没有 worker 消费任务** ❌
5. 任务**永远停在 `queued`**（不是 `failed`，因为没人执行它）

**这与我此前在 `integration-backend-brief.md` 中写的"任务会转为 failed（501）"不一致**——
那是基于 `NullParserAdapter` 被调用的假设。**实际没有调用方，所以任务停在 `queued`。**

**★ 这是本文档修正的一处重要错误。**

---

## 3. 分块实现的关系与接入方案（★ 第 4、5 项）

### 3.1 现状：`app/rag/chunking/` 是空模块

```
backend/app/rag/chunking/__init__.py    ← 空文件
```

**没有任何分块实现。** `app/rag/chunker.py` **不存在**。

### 3.2 与 B 声称成果的关系（待源码到位才能确认）

| B 声称 | 仓库状态 | 结论 |
| --- | --- | --- |
| `app/rag/chunking/chunker.py` | ❌ 不存在 | 待 B 提交 |
| 父块 1600 字符 | 无法核对 | 待源码 |
| 子块 400 字符 | 无法核对 | 待源码 |
| 子块重叠 80 字符 | 无法核对 | 待源码 |
| 普通子块 80–600 字符 | 无法核对 | 待源码 |

**队长决策四**：B 的父子分块算法作为**唯一正式分块算法**。

### 3.3 建议的唯一分块接入方案

**原则**：分块实现只放一处，队长只做编排。

```
【唯一实现位置】
backend/app/rag/chunking/chunker.py          ← B 提供，队长不修改
    ├─ 输入: list[ParsedParagraph]
    └─ 输出: list[ChunkSpec]  （或直接返回 Chunk 可写结构）

【队长侧编排位置】
backend/app/services/ingest_service.py       ← 队长新建（当前不存在）
    ├─ get_parser_adapter().parse(path, ext=...)   → ParsedDocument
    ├─ app.rag.chunking.chunker.chunk(...)         → 块列表
    ├─ 转换为 Chunk ORM 并写库
    └─ 推进任务状态
```

**必须满足的接口要求（供 B 对齐）**：

```python
# B 需提供的函数签名（建议，非强制）
def chunk(
    paragraphs: list[ParsedParagraph],
    *,
    version_id: str,
    parent_size: int = 1600,
    child_size: int = 400,
    child_overlap: int = 80,
    min_child_size: int = 80,
    max_child_size: int = 600,
) -> list[ChunkSpec]: ...

@dataclass(frozen=True)
class ChunkSpec:
    chunk_index: int              # 全局递增，0 起
    chunk_type: str               # 'parent' | 'child'
    parent_local_index: int | None  # 子块指向的父块在列表中的下标
    content: str
    char_count: int
    page_start: int | None
    page_end: int | None
    para_start: int | None
    para_end: int | None
    section_path: str | None
    char_offset_start: int | None
    char_offset_end: int | None
```

**为什么要求返回 `ChunkSpec` 而不是 `Chunk` ORM**：
- B 的模块不应依赖队长的 `models/`（避免循环依赖与职责混淆）
- 队长负责把 `ChunkSpec` 转成 `Chunk`（补 `user_id`、`version_id`、`content_hash`、`id`）
- 这样 B 可以独立测试分块算法，不需要数据库

### 3.4 `chunk_id` 规则（★ 第 5 项核对结果）

**当前实现**（`app/utils/ids.py:make_chunk_id`）：

```python
def make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str:
    if not version_id or len(version_id) < 8:
        raise ValueError(...)
    if chunk_index < 0:
        raise ValueError(...)
    if chunk_type not in {"parent", "child"}:
        raise ValueError(...)
    return f"{version_id[:8]}_{chunk_index:05d}_{chunk_type}"
```

**实测长度**：

| chunk_index | 生成的 ID | 长度 |
| --- | --- | --- |
| 0 | `a1b2c3d4_00000_child` | 20 |
| 1 | `a1b2c3d4_00001_child` | 20 |
| 99999 | `a1b2c3d4_99999_child` | 20 |
| 100000 | `a1b2c3d4_100000_child` | 21 |

**列约束**：`chunks.id` 是 `String(200)` + **PRIMARY KEY**（全局唯一，非版本内唯一）。

### 3.5 ★ 已确认缺陷：`chunk_id` 截断导致跨版本主键碰撞

**实测证据**：

```
v1 = "a1b2c3d4-1111-4000-8000-000000000001"
v2 = "a1b2c3d4-2222-4000-8000-000000000002"

make_chunk_id(v1, 0, 'child') = "a1b2c3d4_00000_child"
make_chunk_id(v2, 0, 'child') = "a1b2c3d4_00000_child"
→ 冲突: True
```

**后果**：第二个版本的所有块**无法入库**（`PRIMARY KEY` 冲突），任务必然失败。

**碰撞概率**（8 位十六进制 = 42.9 亿空间，生日问题）：

| 版本数 | 至少一次碰撞概率 |
| --- | --- |
| 100 | 0.0001% |
| 1,000 | 0.0116% |
| 5,000 | 0.2906% |
| 10,000 | 1.1573% |
| 50,000 | 25.25% |
| 100,000 | 68.78% |

**风险评估**：
- 个人使用（<1000 版本）概率极低（0.01%）
- **但非零**，且一旦发生，该版本**永久无法入库**，无自动恢复
- 现有测试**未覆盖碰撞场景**（`test_utils_and_ports.py` 中无相关用例）

**这与队长决策五冲突**：

> 5. 块ID应使用完整版本标识或等效确定性唯一标识，不继续依赖截断的8位版本ID。

**当前实现正是"截断的 8 位版本 ID"**，需要修改。

### 3.6 最小修复方案（不实施，待授权）

**方案 A（推荐）：用完整 version_id**

```python
def make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str:
    ...
    return f"{version_id}_{chunk_index:05d}_{chunk_type}"
```

- 长度：`36 + 1 + 5 + 1 + 6 = 49` 字符（远小于 200 上限）
- 确定性：✅（纯函数）
- 唯一性：✅（version_id 全局唯一 + chunk_index 版本内唯一）
- **破坏性**：已入库的 chunk_id 全部失效（但当前无真实数据，影响为零）

**方案 B：完整 ID 的哈希前缀**

```python
digest = hashlib.sha256(version_id.encode()).hexdigest()[:16]
return f"{digest}_{chunk_index:05d}_{chunk_type}"
```

- 长度：`16 + 1 + 5 + 1 + 6 = 29` 字符
- 唯一性：16 位十六进制 = 2^64，碰撞概率可忽略
- **优点**：ID 更短，适合未来分布式
- **缺点**：不可读（看不出属于哪个版本）

**方案 C：保留 8 位但加版本内唯一性校验**

不可行——`chunks.id` 是全局主键，版本内唯一无法解决跨版本冲突。

**推荐方案 A**：最简单、可读、无碰撞风险，且长度完全够用。

**修改影响面**（只读核对）：
- `app/utils/ids.py:make_chunk_id` — 1 处
- `tests/unit/test_utils_and_ports.py` — 约 10 处断言（需同步更新）
- `app/models/chunk.py` — docstring 中的示例
- **无数据库迁移需求**（`chunks` 表当前 0 行）

### 3.7 父子关联机制

| 关系 | 实现 | 约束 |
| --- | --- | --- |
| 父块 → 版本 | `version_id` FK CASCADE | — |
| 子块 → 父块 | `parent_id` FK `chunks.id` CASCADE | CHECK 保证子块必有 parent_id |
| 父块自身 | `parent_id = NULL` | CHECK 保证父块必须为 NULL |
| 版本内顺序 | `UNIQUE(version_id, chunk_index)` | — |
| 删除级联 | 删版本 → 删所有块；删父块 → 删子块 | — |

**★ 注意**：`parent_id` 的 `ON DELETE CASCADE` 意味着**删除父块会连带删除子块**。
在重建索引时若先删父块，子块也会被删——`task_service._cleanup_version_chunks()`
是直接按 `version_id` 删，不走级联，所以没问题。

---

## 4. 16 个已实现 REST 路径（★ 第 7、8 项）

### 4.1 完整清单（运行时 `app.openapi()` 导出）

| # | 方法 | 路径 | 成功码 | 其他码 |
| --- | --- | --- | --- | --- |
| 1 | GET | `/api/v1/health` | 200 | — |
| 2 | GET | `/api/v1/system/settings` | 200 | — |
| 3 | GET | `/api/v1/system/stats` | 200 | — |
| 4 | GET | `/api/v1/semesters` | 200 | 422* |
| 5 | POST | `/api/v1/semesters` | 201 | 400, 409, 422* |
| 6 | GET | `/api/v1/semesters/{semester_id}` | 200 | 404, 422* |
| 7 | PATCH | `/api/v1/semesters/{semester_id}` | 200 | 400, 404, 409, 422* |
| 8 | DELETE | `/api/v1/semesters/{semester_id}` | 204 | 404, 409, 422* |
| 9 | GET | `/api/v1/courses` | 200 | 422* |
| 10 | POST | `/api/v1/courses` | 201 | 400, 404, 409, 422* |
| 11 | GET | `/api/v1/courses/{course_id}` | 200 | 404, 422* |
| 12 | PATCH | `/api/v1/courses/{course_id}` | 200 | 400, 404, 409, 422* |
| 13 | DELETE | `/api/v1/courses/{course_id}` | 204 | 404, 409, 422* |
| 14 | GET | `/api/v1/documents` | 200 | 422* |
| 15 | POST | `/api/v1/documents/upload` | **201 / 200** | 400, 404, 413, 415, 422* |
| 16 | GET | `/api/v1/documents/{document_id}` | 200 | 404, 422* |
| 17 | PATCH | `/api/v1/documents/{document_id}` | 200 | 400, 404, 422* |
| 18 | DELETE | `/api/v1/documents/{document_id}` | 204 | 404, 422* |
| 19 | GET | `/api/v1/documents/{document_id}/versions` | 200 | 404, 422* |
| 20 | POST | `/api/v1/documents/{document_id}/versions` | 201 | 404, 409, 413, 415, 422* |
| 21 | GET | `/api/v1/documents/{document_id}/versions/{version_id}/file` | **200 / 206** | 404, **410**, 422* |
| 22 | GET | `/api/v1/documents/{document_id}/chunks` | 200 | 404, 422* |
| 23 | POST | `/api/v1/documents/{document_id}/reindex` | **202** | 404, 409, 422* |
| 24 | GET | `/api/v1/documents/{document_id}/tasks` | 200 | 404, 422* |
| 25 | GET | `/api/v1/tasks/{task_id}` | 200 | 404, 422* |

\* 标记的 422 是 **FastAPI 自动生成的 `HTTPValidationError`**，**实际不会返回**（见 §4.3）。

### 4.2 已确认的契约差异（3 类）

#### 差异 1：422 声明与实际行为不符（★ 阻塞级）

**实测**：

| 请求 | 实际返回 | OpenAPI 声明 |
| --- | --- | --- |
| `POST /semesters` body `{"name": ""}` | **400** `VALIDATION_ERROR` | 400 ✅ + **422** ❌ |
| `POST /semesters` body `{}` | **400** `VALIDATION_ERROR` | 400 ✅ + **422** ❌ |
| `GET /semesters?page=0` | **400** `VALIDATION_ERROR` | **422** ❌ |
| `GET /semesters?page_size=999` | **400** `VALIDATION_ERROR` | **422** ❌ |
| `GET /documents/not-a-uuid` | **404** `DOCUMENT_NOT_FOUND` | 404 ✅ + 422 ❌ |

**结论**：
- 实现**统一用 400**（符合契约 07 §1.2 的 `VALIDATION_ERROR`）
- 但 FastAPI 自动把 `HTTPValidationError` 注册为 **422**，未覆盖
- **前端若按 OpenAPI 生成类型，会以为校验错误是 422**

**修复建议**（待授权）：在 `main.py` 中为所有路由覆盖 422 响应声明，或使用自定义 `openapi()` 移除 422。

#### 差异 2：路径参数声明位置不同

| 契约 | 实现 |
| --- | --- |
| 参数在 **path 层级**（`parameters:` 紧跟在路径下） | 参数在 **operation 层级**（每个 method 内） |

**功能等价**，OpenAPI 规范两者都合法。但：
- 契约的 `$ref` 引用方式（`#/components/parameters/TaskId`）更简洁
- 实现的方式会在每个 method 重复声明

**不构成缺陷**，但会导致 `openapi.yaml` 与运行时 OpenAPI 的**结构差异**。

#### 差异 3：`document_id` 不是 UUID 类型

**实测**：`GET /documents/not-a-uuid` → **404**（不是 400）

**原因**：`documents.py` 中 `document_id: str`（不是 `UUID`）
**契约**：`DocumentId` schema `type: string` ✅ 一致

**结论**：**不是缺陷**，但前端需知道"格式错误的 ID 也返回 404，不是 400"。

### 4.3 关键契约行为核对（★ 第 8 项）

#### `TaskBrief` vs `TaskOut`

| 字段 | `TaskBrief`（上传/重建响应） | `TaskOut`（`GET /tasks/{id}`） |
| --- | --- | --- |
| `id` | ✅ | ✅ |
| `status` | ✅ | ✅ |
| `stage` | ✅ | ✅ |
| `progress` | ✅ | ✅ |
| `version_id` | ❌ | ✅ |
| `document_id` | ❌ | ✅（可为 null） |
| `task_type` | ❌ | ✅ |
| `attempt` | ❌ | ✅（最小 1） |
| `error_code` | ❌ | ✅ |
| `error_message` | ❌ | ✅ |
| `meta` | ❌ | ✅ |
| `created_at` | ❌ | ✅ |
| `started_at` | ❌ | ✅ |
| `finished_at` | ❌ | ✅ |

**契约一致性**：
- `TaskBrief` required = `[id, status, progress]`，`stage` 可选 ✅
- `TaskOut` required = `[attempt, created_at, id, progress, status, task_type, version_id]` ✅
- `attempt` 最小 1 ✅（`enqueue_ingest_task` 默认 `attempt=1`）
- `document_id` 可空 ✅

**★ 但契约中 `Task.document_id` 未标记 nullable**：
```yaml
Task:
  required: [version_id, task_type, attempt, created_at]
  properties:
    document_id: {type: string}     # ← 无 'null'，但非 required
```
实际实现是 `document_id: str | None`。**契约应改为 `type: [string, 'null']`**。

#### 资料状态

**`DocumentStatus` 枚举**（契约与实现完全一致）：
```
pending | parsing | chunking | embedding | ready | failed
```

**★ 关键**：`DocumentListItem` **无顶层 `status`**，状态在 `current_version.status`。
`current_version` 可能为 `null`。

#### 重复上传

| 场景 | 状态码 | `duplicate` | `task` | 说明 |
| --- | --- | --- | --- | --- |
| 新文件 | **201** | `false` | 非 null | — |
| 同用户同哈希 | **200** | `true` | **null** | 返回已有文档 |
| 不同用户同哈希 | **201** | `false` | 非 null | 各自独立（第三轮修复） |

✅ 实现与契约一致。

#### 异步解析失败

**当前实际行为**（本文档修正）：
- 任务创建后**停在 `queued`**
- **没有 worker 消费**，所以**不会**转为 `failed`
- 这与"解析器未实现导致 501"的假设**不同**

**契约预期**（当 worker 存在时）：
- 解析失败 → 任务 `failed` + `error_code` = `PARSE_*` / `PARSER_UNAVAILABLE`
- 版本 `status` = `failed`

#### 404 / 410 / 206 / 202

| 码 | 触发条件 | 实测确认 |
| --- | --- | --- |
| **404** | 资源不存在**或不属于当前用户** | ✅ 跨用户返回 404（不泄露存在性） |
| **410** | 数据库有记录但物理文件丢失 | ✅ `FileMissingError` |
| **206** | 带 `Range` 头的下载 | ✅ `content-range: bytes 0-9/N` |
| **202** | `POST /reindex` 异步接受 | ✅ 返回 `ReindexResponse` |

**★ 410 的语义边界**（第 11 项要求）：
`410` 只表示"此刻文件不在磁盘上"，**不能证明文件可恢复**。
详见 §6。

---

## 5. 阶段五可信度字段的差异（★ 第 9 项）

### 5.1 `semantic_support` 在契约中完全缺失（★ 确认缺陷）

**实测搜索**（全仓，排除 node_modules/.venv）：

| 位置 | 是否出现 |
| --- | --- |
| `backend/app/services/knowledge_ports.py` | ✅ 15 处 |
| `backend/app/agent/minimal_agent.py` | ✅ 7 处 |
| `backend/tests/**` | ✅ 多处 |
| **`docs/contracts/openapi.yaml`** | ❌ **0 处** |
| `docs/architecture/04-rag-design.md` | ❌ 0 处 |
| `docs/architecture/05-agent-design.md` | ❌ 0 处 |

**代码中的定义**：

```python
# app/services/knowledge_ports.py
SEMANTIC_SUPPORT_NOT_CHECKED = "not_checked"

@dataclass(frozen=True)
class CitationSnapshot:
    ...
    semantic_support: str = SEMANTIC_SUPPORT_NOT_CHECKED
```

**结论**：
- 代码**强制**所有引用快照的 `semantic_support` 恒为 `"not_checked"`（符合 AGENTS.md §2.6）
- 但**契约中没有这个字段**，前端无法从契约得知它的存在
- 一旦阶段七实现引用 API，该字段会成为响应的一部分，届时契约必须补上

**这是文档差异，不是代码缺陷。**

### 5.2 `relevance` vs `rrf_score` vs 可信度

| 字段 | 契约 | 代码 | 语义 |
| --- | --- | --- | --- |
| `relevance` | ✅ `CitationDetail` 有，枚举 `high/medium/low/null` | ✅ `citations.relevance` | 相关度**定性分档** |
| `rrf_score` | ✅ `SearchResult` 有 | ✅ `rag/retrieval/rrf.py` | RRF 融合分数 |
| `bm25_score` | ✅ `SearchResult` 有 | ✅ `rag/retrieval/bm25.py` | BM25 原始分 |

**INV-4 约束**：`rrf_score` **不得**展示为百分比或"可信度"。
- 契约中 `rrf_score` 的描述已注明 ✅
- `CitationDetail` 用 `relevance`（定性），**不用** `rrf_score` ✅ 设计正确

### 5.3 SSE 事件定义与实际缺口

**契约定义的 10 个事件**：

| 事件 | data 字段 |
| --- | --- |
| `agent_start` | `run_id`, `session_id`, `user_message_id`, `degraded_mode` |
| `plan_ready` | `intent`, `confidence`, `plan[]` |
| `tool_start` | `step`, `tool`, `args_summary` |
| `tool_result` | `step`, `tool`, `ok`, `summary`, `latency_ms`, `count` |
| `retrieval_result` | `total`, `top_k`, `filters` |
| `graph_update` | `highlight_ids[]`, `mode` |
| **`citation`** | `citation_index`, `citation_id`, `document_title`, `semester_name`, `course_name`, `page_no`, `quote`, `relevance` |
| `answer_delta` | `delta` |
| `done` | `run_id`, `message_id`, `status`, `total_latency_ms`, `total_tokens`, `tool_call_count`, `degraded` |

**差异**：

| # | 差异 | 说明 |
| --- | --- | --- |
| 1 | `citation` 事件**缺** `semantic_support` | 与 §5.1 同源 |
| 2 | `citation` 事件的字段**少于** `CitationDetail` | 缺 `id`（用 `citation_id`）、`chunk_id`、`document`/`version`/`semester`/`course` 嵌套、`is_valid`、`file_available`、`file_url`、`created_at` |
| 3 | `plan_ready` 的 `confidence: 0.88` | ⚠️ **这是"置信度"，与 INV-4 精神冲突**（INV-4 禁止把 RRF 分数当可信度，但这里是 intent 分类置信度，语义不同——需队长确认是否可接受） |
| 4 | 无 `error` 事件定义 | SSE 中途出错如何通知前端？契约未定义 |

### 5.4 `CitationDetail` 契约 vs 数据模型的结构差异（★ 确认）

**契约**（`openapi.yaml:2570`）要求嵌套对象：

```yaml
CitationDetail:
  properties:
    document:
      properties: {id, title, doc_type}
    version:
      properties: {id, version_no, file_ext}
    semester:
      properties: {id, name}
    course:
      properties: {id, name}
    file_available: boolean
    file_url: [string, 'null']
```

**数据模型**（`citations` 表）是**扁平快照**：

```python
document_title: str          # 扁平
semester_name: str | None    # 扁平
course_name: str | None      # 扁平
version_no: int | None       # 扁平
# 没有 document/version/semester/course 的嵌套对象
# 没有 file_available / file_url 字段
```

**差异后果**：
- 实现 `GET /citations/{id}` 时，需要**从扁平字段组装嵌套对象**
- `file_available` 需要实时查询（`knowledge_ports._available_versions`）
- `file_url` 需要拼接（契约说前端拼 `#page=N`）
- **当 `document_id` 为 NULL（硬删除后），嵌套的 `document.id` 该填什么？** 契约未定义

**★ 这是一个契约设计缺口**，阶段七实现引用 API 前必须明确。

### 5.5 已确认的代码缺陷：`CitationSnapshot` 类型违约

**实测证据**（临时库）：

```
硬删除后 citations 实际值：
  document_id: None
  version_id: None
  chunk_id: None

CitationSnapshot 字段声明：
  document_id: str        ← 非 Optional
  version_id: str         ← 非 Optional

构造结果：
  document_id: None       ← 违约
  version_id: None        ← 违约
```

**结论**：
- `load_citation_snapshots()` **能正常返回**（Python 不强制类型）
- 但类型注解**撒谎**，下游若做 `snapshot.document_id.upper()` 会 `AttributeError`
- **契约中 `CitationDetail.document.id` 是 required `string`**，无法表达 None

**修复建议**（待授权）：
```python
@dataclass(frozen=True)
class CitationSnapshot:
    ...
    document_id: str | None    # ← 改为 Optional
    version_id: str | None     # ← 改为 Optional
```

**同时契约需明确**：硬删除后 `document` 对象是 `null` 还是保留 `{id: null}`。

---

## 6. 图谱概览 root 与共享 Mock 建议（★ 第 10 项）

### 6.1 当前契约的 root 定义

**`GET /api/v1/graph`** 的 `root_type` / `root_id` 是**必填 query 参数**：

```yaml
parameters:
  - name: root_type
    required: true
    schema: {enum: [semester, course, concept, document]}
  - name: root_id
    required: true
    schema: {type: string}
  - name: depth
    schema: {type: integer, minimum: 1, maximum: 3, default: 2}
  - name: min_confidence
    schema: {type: number, minimum: 0, maximum: 1, default: 0.4}
  - name: max_nodes
```

**响应 `GraphResponse.meta`** 也含 `root_type` / `root_id`（回显）：

```yaml
meta:
  required: [root_type, root_id, depth, node_count, edge_count, truncated]
```

### 6.2 问题：没有"全局概览"入口

**契约要求必须指定 root**，因此：
- 前端"知识脉络"首页（想展示全局概览）**无法调用** `/graph`
- 必须先选一个学期/课程/概念/文档

**Mock 的 `graph.json`** 中 `meta.root_type = "course"`，`root_id = "crs_..."`，
是**某个课程的子图**，不是全局概览。

### 6.3 建议（不实施）

**建议 1：新增"概览"root_type（推荐）**

```yaml
root_type:
  enum: [semester, course, concept, document, overview]   # ← 加 overview
root_id:
  required: false      # ← overview 时不需要
  description: root_type=overview 时忽略此参数
```

**理由**：
- 语义清晰（"overview" 明确表示"全局概览"）
- 不需要新增路径
- 前端可先调 `root_type=overview` 展示骨架，点击节点后再带具体 root 查询

**建议 2：新增独立路径 `GET /graph/overview`**

- 优点：职责更清晰
- 缺点：多一个路径，契约更大

**建议 1 更轻量**，推荐采用。

### 6.4 共享 Mock 的唯一维护来源（★ 建议）

**现状**：

| 位置 | 内容 | 状态 |
| --- | --- | --- |
| `docs/contracts/mock/*.json` | 20 个 JSON + `index.ts` | ✅ 唯一来源 |
| `frontend/src/` | **无任何 mock 副本** | ✅ 无重复 |

**核对结论**：**当前没有重复维护问题**——前端没有独立的 Mock 副本。

**但存在两个隐患**：

| # | 隐患 | 说明 |
| --- | --- | --- |
| 1 | `mock/index.ts` 是**设计示例**，未被前端引用 | 文件头注明"本文件为设计示例，不是可运行代码" |
| 2 | Mock 中含**契约外字段** | `_comment`（20 个文件全有）、`*_variant`（7 个文件） |

**`_comment` / `*_variant` 清单**：

| 文件 | 契约外字段 |
| --- | --- |
| `agent-run.json` | `_comment` |
| `chat-response.json` | `_comment`, `degraded_variant` |
| `citations.json` | `_comment`, `invalid_variant` |
| `courses.json` | `_comment` |
| `diff.json` | `_comment`, `statistics_summary_variant` |
| `document-detail.json` | `_comment` |
| `documents.json` | `_comment` |
| `errors.json` | `_comment` |
| `graph-concepts.json` | `_comment` |
| `graph.json` | `_comment`, `empty_variant` |
| `health.json` | `_comment` |
| `search-response.json` | `_comment` |
| `semesters.json` | `_comment` |
| `session-detail.json` | `_comment` |
| `sessions.json` | `_comment` |
| `settings.json` | `_comment` |
| `sse-events.json` | `_comment` |
| `stats.json` | `_comment` |
| `tasks.json` | `_comment` |
| `upload-response.json` | `_comment` |

**风险**：若前端直接用 `mockData.graph` 当响应，会多出 `_comment` / `empty_variant` 字段，
与契约不符（虽然 TypeScript 的 excess property check 只在字面量时生效）。

**建议**：
1. **保持 `docs/contracts/mock/` 为唯一来源**（现状已如此，明确写入协作规范）
2. Mock 消费时**剥离** `_comment` / `*_variant`：
   ```typescript
   const { _comment, empty_variant, ...graphResponse } = mockData.graph;
   ```
3. 或在 `mock/index.ts` 中提供 `getMockResponse()` 统一剥离

**不实施**（本轮只提建议）。

---

## 7. 数据安全剩余风险与最小修复（★ 第 11 项）

### 7.1 风险 1：上传时文件先落盘、数据库后提交

**代码顺序**（`document_service.upload_document`）：

```python
stored = save_upload(...)      # 第 571 行：文件已落盘
...
session.flush()                # 第 607 行：DB 写入（未提交）
...
# get_db() 在响应返回后才 commit
```

**真实窗口**：
```
[文件已落盘] ──────────── [flush] ──────── [响应返回] ──────── [commit]
     ↑                                                          ↑
     若此后任何环节失败（校验、唯一约束、请求取消）              若 commit 失败
     → 文件成为孤儿                                            → 文件成为孤儿
```

**后果**：孤儿文件（占空间，但**不影响功能**——内容寻址会复用）

**当前缓解**：
- `scripts/cleanup_orphans.py` 可识别并清理
- 同内容再上传会复用已有文件（不重复占空间）

**严重度**：**低**（可检测、可清理、不影响正确性）

### 7.2 风险 2：删除时文件先删、数据库后提交（★ 更严重）

**代码顺序**（`document_service.delete_document(hard=True)`）：

```python
for version in ...:
    still_referenced = session.scalar(...)      # 检查引用
    if still_referenced:
        continue
    delete_stored_file(_storage_root(), version.file_path)   # ← 立即删除物理文件

session.execute(DocumentVersion.__table__.delete()...)       # 删版本记录
session.execute(Document.__table__.delete()...)              # 删文档记录
# get_db() 在响应返回后才 commit
```

**真实窗口**：
```
[文件已删除] ──── [DELETE 记录] ──── [响应返回] ──── [commit]
     ↑                                                ↑
     文件已永久消失                              若 commit 失败
                                                  → 记录恢复，但文件没了
                                                  → 410 永久
```

**后果**：
- 数据库记录**恢复**（事务回滚）
- 物理文件**已永久删除**（无法回滚）
- 下载返回 **410 `FILE_MISSING`**，**永久无法恢复**
- **用户看到"资料存在"但永远打不开**

**严重度**：**高**

### 7.3 ★ 关键澄清：410 不能证明文件可恢复

队长明确要求：「不将 410 错误视为文件可恢复的证明」。

**准确表述**：

| 陈述 | 是否成立 |
| --- | --- |
| "410 表示此刻文件不在磁盘上" | ✅ 成立 |
| "410 表示数据库有记录但文件缺失" | ✅ 成立 |
| "410 表示文件**可以**恢复" | ❌ **不成立** |
| "410 表示文件**可能**被恢复" | ⚠️ 仅当有备份/回收站时成立 |

**`FileMissingError` 的真实语义**：
```python
class FileMissingError(AppError):
    code = "FILE_MISSING"
    http_status = HTTPStatus.GONE    # 410 Gone
```

`410 Gone` 的 HTTP 语义是"**永久**不可用"。
用它表示"文件暂时缺失"，**语义上是矛盾的**——但这是现有设计。

**准确的风险表述**：
> 硬删除时若数据库事务提交失败，物理文件已永久删除且无恢复机制。
> 此时 `410 FILE_MISSING` 只是"文件不存在"的**错误提示**，
> **不构成**"文件可恢复"或"数据未丢失"的证据。
> 真实数据已经丢失。

### 7.4 最小安全修复方案（按优先级）

#### 方案 A（推荐）：提交后清理（after-commit cleanup）

**思路**：把文件删除**推迟到事务提交成功之后**。

```python
# 伪代码
def delete_document(session, *, user_id, document_id, hard=False):
    ...
    if hard:
        # 1. 先记录待删文件（不实际删除）
        pending_files = []
        for version in ...:
            if not still_referenced:
                pending_files.append(version.file_path)

        # 2. 删数据库记录
        session.execute(DocumentVersion.__table__.delete()...)
        session.execute(Document.__table__.delete()...)

        # 3. 注册"提交后回调"
        session.info.setdefault("post_commit_cleanup", []).extend(pending_files)
```

在 `get_db()` 中：
```python
def get_db():
    session = get_session_factory()()
    try:
        yield session
        session.commit()
        # ★ 提交成功后才删文件
        for path in session.info.pop("post_commit_cleanup", []):
            try:
                delete_stored_file(_storage_root(), path)
            except Exception:
                logger.warning("提交后清理失败，残留孤儿文件 path=%s", path)
    except BaseException:
        session.rollback()
        # ★ 回滚时不删文件（文件仍在，记录也恢复）
        session.info.pop("post_commit_cleanup", None)
        raise
    finally:
        session.close()
```

**优点**：
- 提交失败 → 文件保留 → 数据完整
- 提交成功 → 文件清理 → 无孤儿
- 改动局限在 `document_service` + `database.py`

**缺点**：
- 需要修改 `get_db()`（公共依赖）
- 若进程在 commit 后、清理前崩溃 → 孤儿文件（可清理，低风险）

**严重度降低**：从"数据永久丢失"降到"可能残留孤儿文件"

#### 方案 B：延迟删除（软删除标记 + 定期清理）

**思路**：硬删除时只标记 `deleted_at`，文件由后台任务延迟清理。

```python
# 硬删除 → 只标记，不动文件
document.deleted_at = now
# 新增字段标记"待物理清理"
version.file_pending_delete = True
```

后台任务扫描 `file_pending_delete=True` 且超过 N 天的记录，再删文件。

**优点**：
- 有宽限期（误删可恢复）
- 提交失败无影响（本来就没删）

**缺点**：
- 需要新增字段（数据库变更）
- 需要后台任务
- 用户以为"已删除"，实际文件还在（隐私顾虑）

#### 方案 C：可靠补偿（删除日志 + 启动自检）

**思路**：删除前先写"待删日志"到数据库，启动时检查并补偿。

**优点**：无需改 `get_db()`
**缺点**：需要新表或字段，复杂度高

### 7.5 推荐组合

| 风险 | 方案 | 理由 |
| --- | --- | --- |
| 删除时文件先删（高风险） | **方案 A（提交后清理）** | 改动最小，风险降级最明显 |
| 上传时文件先写（低风险） | 保留现状 + 孤儿清理脚本 | 已有缓解措施，不影响正确性 |
| TOCTOU（检查与删除间） | 方案 A 顺带缓解 | 提交后清理时再检查一次引用 |

**方案 A 的额外好处**：提交后清理时**重新检查引用**，可消除 TOCTOU 窗口。

### 7.6 关于 TOCTOU 的准确表述

**当前窗口**：
```
[检查 still_referenced = 0] ──── [delete_stored_file] ──── [commit]
                    ↑                                        ↑
        此时另一事务创建了                              若此时 commit
        引用同一文件的版本                               失败 → 文件已删
```

**方案 A 后**：
```
[检查引用] ──── [DELETE 记录] ──── [commit] ──── [再次检查引用] ──── [删文件]
                                                      ↑
                                          此时检查是提交后的
                                          若仍有引用则跳过
```

**残余风险**：commit 后、删文件前，另一事务创建引用 —— 但此时该事务会
**重新写入文件**（内容寻址，文件已被删则 `save_upload` 会重新落盘），
所以不会导致"记录指向不存在的文件"。

**结论**：方案 A 可把 TOCTOU 从"数据破坏"降级为"极短窗口内的重复写文件"。

---

## 8. 已确认缺陷 / 文档差异 / 潜在风险 / 待定事项（★ 第 12 项）

### 8.1 已确认缺陷（有实测证据，需修复）

| # | 缺陷 | 位置 | 严重度 | 证据 |
| --- | --- | --- | --- | --- |
| **D-1** | `chunk_id` 截断 8 位导致跨版本主键碰撞 | `app/utils/ids.py:make_chunk_id` | **高**（碰撞后该版本永久无法入库） | 实测两个 UUID 前 8 位相同 → ID 相同；10,000 版本时碰撞率 1.16% |
| **D-2** | `CitationSnapshot.document_id`/`version_id` 声明 `str` 但实际为 `None` | `app/services/knowledge_ports.py:110` | 中（下游可能 AttributeError） | 实测硬删除后构造成功但字段为 None |
| **D-3** | 硬删除时文件在事务提交前被删除，提交失败则文件永久丢失 | `app/services/document_service.py:924` | **高**（数据永久丢失） | 源码顺序确认 + 410 语义分析 |
| **D-4** | `get_parser()` 返回 `None`/不符合协议时无校验 | `app/services/parsing_port.py:178` | 中（调用方崩溃） | 源码确认无 `isinstance` 检查 |
| **D-5** | `get_parser()` 内部真实故障被降级为"未实现" | `app/services/parsing_port.py:180` | 中（误导排查） | 源码确认 `except Exception` 后返回 NullAdapter |
| **D-6** | 前端 `toApiError` 读 `data.code`，后端实际是 `data.error.code` | `frontend/src/api/client.ts:37` | **高**（所有错误码退化为 `HTTP_ERROR`） | 实测后端返回 `{"error":{"code":...}}`，前端读顶层 |
| **D-7** | OpenAPI 声明 422 但实际返回 400 | FastAPI 自动生成未覆盖 | 中（前端按契约写会漏处理 400） | 实测 5 种校验场景全部返回 400 |

### 8.2 文档差异（非代码缺陷，需补文档）

| # | 差异 | 说明 |
| --- | --- | --- |
| **X-1** | `semantic_support` 存在于代码但契约中完全没有 | 阶段七实现引用 API 前必须补契约 |
| **X-2** | `Task.document_id` 契约未标 nullable，实现可空 | 契约应改 `type: [string, 'null']` |
| **X-3** | `CitationDetail` 要求嵌套对象，模型是扁平快照 | 实现时需组装；硬删除后 `document` 为 null 的语义未定义 |
| **X-4** | `ParseError.code` 是 `INTERNAL_ERROR` 而非 `PARSE_FAILED` | 422 + `INTERNAL_ERROR` 语义混乱 |
| **X-5** | SSE `citation` 事件字段少于 `CitationDetail` | 无 `is_valid`/`file_available`/`file_url` |
| **X-6** | SSE 无 `error` 事件定义 | 流中途出错如何通知前端未定义 |
| **X-7** | 路径参数声明位置：契约 path 级 vs 实现 operation 级 | 功能等价，结构差异 |
| **X-8** | Mock 含 `_comment`（20 文件）/`*_variant`（7 文件）契约外字段 | 消费时需剥离 |
| **X-9** | `/graph` 必须指定 root，无"全局概览"入口 | 前端首页无法调用 |
| **X-10** | 前端健康类型缺多个已实现字段（`expected_tables`/`missing_tables`/`service_reachable`/`verified`/`note` 等） | 前端类型滞后 |

### 8.3 潜在风险（无实测证据，需关注）

| # | 风险 | 说明 |
| --- | --- | --- |
| **R-1** | 上传时文件先写、DB 后提交 → 孤儿文件 | 已有清理脚本缓解，低风险 |
| **R-2** | `chunks.parent_id` 的 `ON DELETE CASCADE` 会连带删子块 | 重建索引时若按父块删会误删子块（当前按 version_id 删，安全） |
| **R-3** | `plan_ready` 事件的 `confidence: 0.88` 可能被误读为"可信度" | 与 INV-4 精神需队长确认 |
| **R-4** | 多进程并发下的 SQLite 锁行为未验证 | 线程级已验证，进程级未验证 |
| **R-5** | 迁移脚本依赖手写 DDL 与 ORM 同步 | 若 ORM 再改而 DDL 未改，迁移会漏字段 |

### 8.4 等待 B / C 实际接口才能判断的事项

| # | 事项 | 需要什么 |
| --- | --- | --- |
| **W-1** | B 的 `parse_file` / `parse_bytes` / `parse` 三个入口的关系与差异 | B 的 `registry.py` 源码 |
| **W-2** | B 的 `cleaner.py` 的 `offset_map` 结构与 `char_offset_start/end` 的对应关系 | B 的 `cleaner.py` 源码 |
| **W-3** | B 的 `versioning.py` 的"版本候选"语义与人工确认流程 | B 的 `versioning.py` 源码 |
| **W-4** | B 的分块算法是否直接产出 `ChunkSpec` 还是 `Chunk` ORM | B 的 `chunker.py` 源码 |
| **W-5** | B 的 107 项测试覆盖了哪些边界 | B 的测试文件 |
| **W-6** | C 的 97 项 Vitest / 5 项 Playwright 的实际内容 | C 的完整前端代码 |
| **W-7** | C 的 TypeScript 类型定义与 API 函数签名 | C 的 `src/types/`、`src/api/` |
| **W-8** | C 是否已按 `data.error.code` 处理错误 | C 的 `client.ts` 实际版本 |

---

## 9. B 接入所需的适配器与分块接口要求

### 9.1 B 必须提供的文件（最小集）

```
backend/app/parsers/
├── __init__.py          ← 已存在（空）
├── base.py              ← 待 B 提供
├── pdf_parser.py        ← 待 B 提供
├── docx_parser.py       ← 待 B 提供
├── markdown_parser.py   ← 待 B 提供
├── text_parser.py       ← 待 B 提供
├── cleaner.py           ← 待 B 提供
├── versioning.py        ← 待 B 提供
└── registry.py          ← ★ 关键：必须提供 get_parser()
```

### 9.2 `registry.py` 的硬性要求

```python
def get_parser() -> DocumentParserPort:
    """返回满足 DocumentParserPort 协议的解析器实例。

    Raises:
        ImportError: 依赖缺失（不捕获，让队长侧看到真实原因）
        RuntimeError: 初始化失败（不捕获）
    """
```

**必须满足**：
1. 返回值 `isinstance(parser, DocumentParserPort)` 为 `True`
2. `parser.version` 是**字符串属性**（property）
3. `parser.parse(path, ext=...)` 可调用
4. **不得返回 `None`**
5. **不得在内部吞掉真实异常后返回占位对象**

### 9.3 `chunker.py` 的接口要求（建议）

```python
@dataclass(frozen=True)
class ChunkSpec:
    chunk_index: int
    chunk_type: str                    # 'parent' | 'child'
    parent_local_index: int | None     # 子块指向父块在返回列表中的下标
    content: str
    char_count: int
    page_start: int | None
    page_end: int | None
    para_start: int | None
    para_end: int | None
    section_path: str | None
    char_offset_start: int | None
    char_offset_end: int | None

def chunk(
    paragraphs: list[ParsedParagraph],
    *,
    version_id: str,
    parent_size: int = 1600,
    child_size: int = 400,
    child_overlap: int = 80,
    min_child_size: int = 80,
    max_child_size: int = 600,
) -> list[ChunkSpec]: ...
```

**约束**：
- `chunk_index` 从 0 开始，全局递增，不跳号
- `chunk_type='parent'` 时 `parent_local_index` 必须为 `None`
- `chunk_type='child'` 时 `parent_local_index` 必须非 `None`
- **不返回 `Chunk` ORM**（避免依赖 `models/`）
- **不生成 `chunk_id`**（由队长侧统一生成，保证规则一致）

### 9.4 队长侧需要新建的编排层

```
backend/app/services/ingest_service.py     ← 当前不存在，需新建
```

职责：
1. 从 `processing_tasks` 取 `queued` 任务
2. 调 `get_parser_adapter().parse()`
3. 调 `chunker.chunk()`
4. `ChunkSpec` → `Chunk` ORM（补 `id`/`user_id`/`version_id`/`content_hash`）
5. 写库 + 更新 `version.chunk_count`
6. 推进任务状态（`start_task` → `update_progress` → `succeed_task`）
7. 异常时 `fail_task` 并写 `error_code`

### 9.5 分块算法唯一性保证

| 要求 | 落实方式 |
| --- | --- |
| 唯一实现 | 只在 `app/rag/chunking/chunker.py` |
| 队长不改算法 | 队长只调用，不复制/不修改 |
| 可独立测试 | B 可单测 `chunk()`，不需要数据库 |
| 参数可配 | 通过关键字参数传入，不硬编码 |

---

## 10. C 接入所需的真实 API 字段与状态约定

### 10.1 已实现接口的字段（以运行时为准）

#### 学期 `SemesterOut`

```typescript
interface SemesterOut {
  id: string;
  name: string;
  academic_year: string;
  term_no: number;
  start_date: string | null;
  end_date: string | null;
  note: string | null;
  course_count: number;      // ★ 注意：不是 courses_count
  document_count: number;    // ★ 注意：单数 document
  created_at: string;
  updated_at: string;
}
```

#### 课程 `CourseOut`

```typescript
interface CourseOut {
  id: string;
  semester_id: string;
  semester_name: string | null;
  name: string;
  code: string | null;
  teacher: string | null;
  credit: number | null;      // ★ 注意：不是 credits
  sort_order: number;
  description: string | null;
  document_count: number;
  concept_count: number;
  created_at: string;
  updated_at: string;
}
```

#### 上传响应 `UploadResponse`

```typescript
interface UploadResponse {
  document: {
    id: string;
    title: string;
    course_id: string;
    doc_type: 'slide' | 'note' | 'paper' | 'exercise' | 'other';
    version_count: number;
    // ★ 只有这 5 个字段，没有 course_name/semester_name/created_at
  };
  version: DocumentVersionSummary;
  task: TaskBrief | null;
  duplicate: boolean;
  message: string | null;
}
```

#### 资料列表 `DocumentListItem`

```typescript
interface DocumentListItem {
  id: string;
  course_id: string;
  course_name: string | null;
  semester_id: string | null;
  semester_name: string | null;
  title: string;
  doc_type: DocType;
  description: string | null;
  version_count: number;
  current_version: DocumentVersionSummary | null;   // ★ 可能为 null
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
  // ★ 没有顶层 status！状态在 current_version.status
}
```

#### 版本 `DocumentVersionSummary`

```typescript
interface DocumentVersionSummary {
  id: string;
  version_no: number;
  file_name: string;
  file_ext: string;
  file_size: number;
  sha256: string | null;
  status: 'pending' | 'parsing' | 'chunking' | 'embedding' | 'ready' | 'failed';
  page_count: number | null;
  chunk_count: number;
  parent_chunk_count: number;
  char_count: number | null;
  parser_version: string | null;
  error_message: string | null;
  created_at: string;
  ready_at: string | null;
}
```

#### 任务 `TaskOut` / `TaskBrief`

```typescript
interface TaskBrief {
  id: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'canceled';
  stage: 'parse' | 'clean' | 'chunk' | 'embed' | 'persist' | null;
  progress: number;          // 0-100
}

interface TaskOut extends TaskBrief {
  version_id: string;
  document_id: string | null;   // ★ 可空
  task_type: 'ingest' | 'reindex' | 'concept_extract' | 'graph_build';
  attempt: number;              // ★ 最小 1
  error_code: string | null;
  error_message: string | null;
  meta: Record<string, unknown> | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}
```

#### 统计 `StatsResponse`

```typescript
interface StatsResponse {
  semesters: number;        // ★ 复数
  courses: number;
  documents: number;        // ★ 复数
  document_versions: number;
  chunks: number;
  concepts: number;
  relations: number;
  sessions: number;
  messages: number;
  storage: {
    documents_bytes: number;   // ★ 嵌套
    vector_count: number;
  };
  today: {
    llm_calls: number;
    total_tokens: number;
  };
}
```

#### 错误响应（★ 前端当前解析错误）

```typescript
// ★ 真实结构
interface ApiErrorResponse {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown> | null;
    request_id: string;
  };
}

// ★ 前端当前假设（错误）
interface WrongShape {
  code?: string;      // ← 顶层不存在
  message?: string;   // ← 顶层不存在
}
```

**必须修正 `toApiError`**：
```typescript
const data = axiosError.response?.data as ApiErrorResponse | undefined;
return {
  code: data?.error?.code ?? 'HTTP_ERROR',        // ← 改这里
  message: data?.error?.message ?? axiosError.message,  // ← 改这里
  status,
};
```

### 10.2 状态码约定（前端必须处理）

| 码 | 场景 | 前端动作 |
| --- | --- | --- |
| 200 | 成功 | — |
| 201 | 创建成功 | — |
| 202 | 异步接受（reindex） | 轮询任务 |
| 204 | 删除成功（**无响应体**） | 不要读 `.data` |
| **400** | **参数校验失败** | 读 `error.details.field` / `details.reason` |
| 404 | 不存在**或不属于当前用户** | 提示"不存在"，**不要**说"无权限" |
| 409 | 冲突 | 读 `error.code` 区分（`SEMESTER_NAME_EXISTS` 等） |
| **410** | 文件丢失 | 提示"文件不可用"（**不是**"已删除"） |
| 413 | 文件过大 | 提示 50 MB 上限 |
| 415 | 格式不支持 | 提示支持格式 |
| 422 | **契约声明但实际不返回** | ⚠️ 仍需处理（防御） |
| 501 | 功能未实现 | 提示"模块未就绪" |

### 10.3 前端已知缺口（需 C 补齐）

| # | 缺口 | 影响 |
| --- | --- | --- |
| 1 | `toApiError` 读错字段 | **所有错误码退化** |
| 2 | 只有 `fetchHealth` 一个 API 函数 | 无法调用学期/课程/资料接口 |
| 3 | 3 个页面是占位页 | 无实际功能 |
| 4 | 健康类型缺 9 个已实现字段 | 类型不完整 |
| 5 | 无 SSE 客户端 | 无法接流式问答 |
| 6 | 无 PDF.js 集成 | 无法预览 |
| 7 | 无 Cytoscape 集成 | 无法渲染图谱 |

---

## 11. 需要修改的公共契约清单

> **本轮未修改任何契约**。以下为待授权清单。

| # | 契约位置 | 修改内容 | 优先级 | 原因 |
| --- | --- | --- | --- | --- |
| **C-1** | `Task.document_id` | 改为 `type: [string, 'null']` | 中 | 实现可空（无 document 的 reindex 任务） |
| **C-2** | 所有路径的 `422` 响应 | 移除或改为 `400` | 中 | 实际不返回 422 |
| **C-3** | `CitationDetail` | 补 `semantic_support` 字段（enum `not_checked`） | 中 | 代码已实现，契约缺失 |
| **C-4** | `CitationDetail.document` / `.version` | 明确硬删除后为 `null` 的语义 | **高** | 当前无法表达"来源已删" |
| **C-5** | `GET /graph` 的 `root_type` | 增加 `overview` 枚举值；`root_id` 改为条件必填 | 中 | 无全局概览入口 |
| **C-6** | SSE `citation` 事件 | 补 `is_valid` / `file_available` / `file_url` | 中 | 与 `CitationDetail` 对齐 |
| **C-7** | SSE | 新增 `error` 事件定义 | 中 | 流中途出错无法通知 |
| **C-8** | `ParseError` 的 `code` | 从 `INTERNAL_ERROR` 改为 `PARSE_FAILED` | 中 | 语义清晰 |
| **C-9** | `openapi.yaml` 与运行时 OpenAPI | 路径参数声明位置统一 | 低 | 结构差异 |
| **C-10** | 软删除后下载 404 | 明确写入契约（当前是实现层收紧） | 中 | 前端需知道 |

**修改顺序建议**：C-4 → C-1 → C-3 → C-2 → C-5 → C-6/C-7 → C-8 → C-10 → C-9

---

## 12. 阶段六集成验收门槛

### 12.1 后端（队长）

| # | 门槛 | 验证方式 |
| --- | --- | --- |
| 1 | `chunk_id` 不再截断（D-1 修复） | 单测：两个 UUID 前 8 位相同 → ID 不同 |
| 2 | 硬删除改为提交后清理（D-3 修复） | 单测：提交失败后文件仍存在 |
| 3 | `CitationSnapshot` 类型修正（D-2） | 单测：硬删除后 `document_id is None` 且类型允许 |
| 4 | `get_parser_adapter` 加校验与独立异常（D-4/D-5） | 单测：`get_parser()` 返回 None → 抛 `ParserInitializationError` |
| 5 | `ingest_service.py` 实现完整流水线 | 集成测试：上传 → 解析 → 分块 → 入库 → 任务 succeeded |
| 6 | 全量测试通过 | `pytest` 0 failed |
| 7 | Ruff 通过 | `ruff check` + `ruff format --check` |
| 8 | 契约校验 7/7 | `validate_contracts.py` |

### 12.2 队员 B（解析器）

| # | 门槛 | 验证方式 |
| --- | --- | --- |
| 1 | `registry.py` 提供 `get_parser()` 且返回满足协议的对象 | `isinstance(get_parser(), DocumentParserPort)` |
| 2 | 107 项测试在**本仓库**可运行通过 | `pytest tests/unit/test_parsers*.py` |
| 3 | 不修改 `app/services/`、`app/models/`、`app/api/` | `git diff --stat` 检查 |
| 4 | `parse()` 不修改输入文件 | 前后哈希一致 |
| 5 | 加密/无文本层/编码错误分别抛对应异常 | 单测 |
| 6 | `para_index` 从 0 严格递增 | 单测 |

### 12.3 队员 C（前端）

| # | 门槛 | 验证方式 |
| --- | --- | --- |
| 1 | `toApiError` 读 `data.error.code`（D-6 修复） | 单测：mock 400 响应 → 得到 `VALIDATION_ERROR` |
| 2 | 学期/课程/资料 CRUD 页面可真实调用后端 | 手动联调 |
| 3 | 上传重复返回 200 时正确跳转 | 手动联调 |
| 4 | 下载 404 / 410 分别处理 | 单测 |
| 5 | 类型定义与运行时 OpenAPI 一致 | `tsc --noEmit` + 人工核对 |
| 6 | Vitest 全通过 | `npm run test:run` |
| 7 | 生产构建通过 | `npm run build` |

### 12.4 三方联调

| # | 门槛 | 前置 |
| --- | --- | --- |
| 1 | 真实数据库已迁移（备份后） | 队长授权 |
| 2 | 上传 → 解析 → 分块 → 入库全链路打通 | B + 队长 |
| 3 | 前端能展示真实资料列表与任务进度 | C + 队长 |
| 4 | 下载与 PDF.js 预览可用 | C + 队长 |
| 5 | 契约校验通过且 OpenAPI 与实际一致 | 队长 |

---

## 13. 当前 Git 状态

```
分支：feature/leader-core-backend（未切换）
HEAD：1a02b01a54da22e1674bbc824d57f57fd40551b8（未变）

git status --porcelain：91 项
  - 已跟踪修改：8 项
  - 未跟踪：83 项

git diff --stat：8 files changed, 627 insertions(+), 64 deletions(-)
git diff --check：无输出（exit 0）
```

**已跟踪修改的 8 个文件**（均为前几轮成果，本轮未动）：

```
backend/app/api/v1/router.py
backend/app/llm/deepseek_client.py
backend/app/main.py
backend/app/models/__init__.py
backend/app/services/health_service.py
backend/tests/conftest.py
backend/tests/unit/test_health_checks.py
docs/architecture/03-database-design.md
```

**本轮新增**：仅本文档 `docs/ai-records/stage-06-leader-integration-contract.md`。

**本轮未修改**：
- ❌ 业务代码（`app/` 下零改动）
- ❌ 数据库
- ❌ `openapi.yaml`
- ❌ 共享 Mock
- ❌ 依赖 / 锁文件
- ❌ 其他成员文件（`parsers/`、`rag/chunking/`、`frontend/` 零改动）

**未执行**：
- ❌ `git add` / `commit` / `push` / `merge` / `rebase` / `reset` / `stash` / `clean`
- ❌ 分支切换
- ❌ 真实数据库迁移
- ❌ 付费 API 调用
- ❌ Docker
- ❌ 模型下载
- ❌ 全量重复测试（只做了定向只读核对）

---

## 14. 未确认事项汇总

### 14.1 阻塞集成（必须先解决）

| # | 事项 | 等待谁 |
| --- | --- | --- |
| 1 | B 的 9 个文件进入本仓库 | 队员 B |
| 2 | C 的实际前端代码（业务页面/SSE/PDF.js/Cytoscape） | 队员 C |
| 3 | B 的完整函数签名与数据结构 | 队员 B |
| 4 | C 的 TypeScript 类型与 API 函数签名 | 队员 C |

### 14.2 需队长决策

| # | 事项 | 选项 |
| --- | --- | --- |
| 1 | `chunk_id` 修复方案 | A（完整 version_id，推荐）/ B（16 位哈希） |
| 2 | 硬删除安全修复方案 | A（提交后清理，推荐）/ B（延迟删除）/ C（补偿日志） |
| 3 | 图谱 root 方案 | 加 `overview` 枚举（推荐）/ 新增 `/graph/overview` 路径 |
| 4 | `plan_ready.confidence` 是否保留 | 保留 / 改名 / 移除 |
| 5 | 契约修改顺序 | 见 §11 |
| 6 | 真实数据库迁移时机 | 待集成前 |

### 14.3 待三方共同确认

| # | 事项 | 涉及方 |
| --- | --- | --- |
| 1 | 块列表展示粒度（父块/子块如何区分 UI） | B + C |
| 2 | 无页码格式（DOCX/MD/TXT）的前端定位方式 | B + C |
| 3 | `section_path` 的展示形式（面包屑/标题层级） | B + C |
| 4 | 422 的 4 种 `PARSE_*` 错误码的前端文案 | B + C |
| 5 | `warnings` 是否展示 | B + C |
| 6 | 任务 `progress` 的粒度（当前无 worker，永远 0） | 队长 + C |

---

## 15. 本轮核对的方法与局限

### 15.1 方法

| 项 | 方式 |
| --- | --- |
| 源码核对 | `read` / `grep` 逐行确认 |
| 运行时 OpenAPI | `create_app().openapi()` 导出 |
| HTTP 行为 | `TestClient` + 临时库实测 |
| 数据行为 | 临时 SQLite + `build_engine()`（含 PRAGMA foreign_keys） |
| 契约对照 | `yaml.safe_load` + 逐字段比对 |
| 成果存在性 | `git ls-files` / `git ls-tree` / `git log --all` / `worktree list` |

### 15.2 局限（如实声明）

| # | 局限 | 影响 |
| --- | --- | --- |
| 1 | **B 的源码不存在**，无法核对签名 | §1、§3 中 B 相关部分只能给出要求，不能核对实现 |
| 2 | **C 的源码是骨架**，无法核对 97/5 项测试 | §10 只能给出后端字段，不能核对前端类型 |
| 3 | 未运行全量测试（遵守"不进行全量重复测试"） | 本文档的缺陷均基于源码+定向实测，未依赖测试结果 |
| 4 | 未验证多进程并发 | 线程级已在前轮验证 |
| 5 | 未验证真实 ChromaDB / Ollama | 本轮不涉及 |
| 6 | 未检查 `frontend/node_modules` 内容 | 仅核对源码与 `package.json` |

### 15.3 临时脚本（已清理）

本轮使用了 4 个临时脚本做定向验证：
- `verify_snapshot.py` — 验证 `CitationSnapshot` 类型违约
- `verify_http_codes.py` — 验证 400 vs 422
- `verify_error_shape.py` — 验证前端错误解析不匹配
- `check_brief.py` — 核对上一轮文档字段

**均已删除，未留在仓库。**

---

## 16. 结论

### 16.1 本轮交付

1. **真实解析端口的完整源码级定义**（§1）— 含默认值、类型、签名、异常映射、调用链
2. **解析结果到数据库的转换缺口**（§2）— 11 个未实现环节
3. **分块实现关系与接入方案**（§3）— 含 `chunk_id` 碰撞缺陷与修复建议
4. **16 个 REST 路径的字段与状态约定**（§4、§10）
5. **7 个已确认缺陷 + 10 个文档差异 + 5 个潜在风险 + 8 个待定事项**（§8）
6. **契约修改清单 10 项**（§11）
7. **集成验收门槛 4 类**（§12）
8. **两项成果缺失的事实认定**（§0）

### 16.2 最重要的三个发现

| # | 发现 | 影响 |
| --- | --- | --- |
| 1 | **B 的 9 个文件、C 的业务页面均不在本仓库** | 集成无法开始，必须先补齐 |
| 2 | **`chunk_id` 截断导致跨版本主键碰撞**（10,000 版本时 1.16%） | 与队长决策五直接冲突，需修复 |
| 3 | **硬删除时文件在事务提交前删除，提交失败则永久丢失** | 数据安全高风险，需改为提交后清理 |

### 16.3 一处自我修正

我在上一份 `integration-backend-brief.md` 中写：

> "上传后任务会失败（501），**不是**上传失败"

**这是错误的。** 实际没有 worker 调用解析器，任务**永远停在 `queued`**，不会变成 `failed`。
本文档 §2.4 已修正。

---

**完成状态：只读核对与交接文档已交付。未修改任何业务代码、数据库、契约、Mock、依赖或其他成员文件。未执行任何 Git 写入。等待三方接口统一及后续修改授权。**
