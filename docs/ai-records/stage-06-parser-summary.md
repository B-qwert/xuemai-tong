# 阶段六：资料解析与数据处理模块开发记录（队员 B）

> 文档状态：阶段六工作记录（2026-12-20，草稿，待队长审核）
> 性质：队员 B 主责的**独立解析/清洗/分块/版本识别模块 + 合成样例 + 评估问题样例**
> 脱敏说明：本机绝对路径、账号信息已替换为通用描述；未记录任何真实密钥。

---

## 1. 使用的 AI 工具

| 项 | 值 |
| --- | --- |
| 工具 | DeepSeek Harness（DSH） |
| 实际模型 | `deepseek-v4.1-flash`（会话运行时给定） |
| 交互方式 | Web GUI 对话，AI 直接调用 PowerShell / 文件读写 / 测试命令 |
| 说明 | 未使用 DeepSeek 付费 API（未设置 `DEEPSEEK_API_KEY`，健康检查与测试均未发起真实请求） |

> 提醒：本文件是**压缩后的阶段汇总**，不是完整原始对话；完整原始交互请在本机保存会话记录，且提交前须确认不含密钥或隐私。

---

## 2. 环境与仓库基线

| 项 | 值 |
| --- | --- |
| 操作系统 | Windows 11 家庭中文版 10.0.26300，64 位 |
| 本地仓库路径 | `<工作目录>/xuemai-tong` |
| 仓库 | https://github.com/B-qwert/xuemai-tong |
| 分支 | `feature/parser-ingestion`（自 `develop` 创建） |
| 基线 | `develop` = `1a02b01a54da22e1674bbc824d57f57fd40551b8` |
| 工具 | Git 2.54.0.windows.1、uv 0.14.0（官方脚本安装）、Python 3.12.16（`uv python install 3.12`） |
| 依赖 | `uv sync --extra dev --python 3.12`（180 包解析、58 包安装，镜像源仅本次终端临时设置）；**未安装** `ai`、`embedding-local` |

> 未执行任何 commit / push / merge；`backend/uv.lock` 曾因镜像源被 `uv sync` 改写，已 `git checkout -- backend/uv.lock` 恢复，最终 `git diff -- backend/uv.lock` 为空。

---

## 3. 任务与人工/AI 分工

| 项 | 内容 |
| --- | --- |
| 任务来源 | 队长下发的阶段六提示词（实现统一的四格式解析、清洗、父子分块、重复与版本识别、合成样例与评估问题样例） |
| 机械性工作 | **全部由 AI 完成**：环境检查、依赖安装、编码、写测试、跑测试、生成样例与评估数据 |
| 人工/队长需确认 | ①技术路线与公共接口；②`backend/app/parsers/base.py` 类型定义；③`backend/app/rag/chunking/` 归属（见 §7）；④版本识别放置位置；⑤合成样例内容与评估问题的人工审阅与标注 |

---

## 4. 已读设计文档（实际读取）

1. `AGENTS.md`（436 行）
2. `CONTRIBUTING.md`（813 行）
3. `docs/README.md`（341 行）
4. `docs/architecture/04-rag-design.md`（1319 行，§2 为核心）
5. `docs/architecture/03-database-design.md`（1739 行，§3、§5、§6、§7、§10、§11、§12）
6. `docs/architecture/09-project-structure.md`
7. `docs/architecture/11-testing-evaluation.md`（711 行）
8. `docs/planning/team-division.md`（341 行）
9. `docs/planning/task-backlog.md`（T-301、T-306、T-901~T-903 详卡）
10. `docs/planning/acceptance-criteria.md`（290 行）
11. `docs/architecture/05-agent-design.md` 预算约束（AGENTS §2.5 对应）
12. `sample-data/README.md`（190 行）、`evaluation/README.md`（262 行）
13. `docs/architecture/02-system-architecture.md`（隐私表述相关章节）
2、3、9~13 项以相关章节为主。

未逐篇读取：`00`、`01`、`06`、`07`、`08`、`10`、`12`、`docs/contracts/openapi.yaml` 全文（仅通过目录/章节标题确认与 parsing 无关，未改任何契约）。

---

## 5. 技术决策

| # | 决策 | 理由 |
| --- | --- | --- |
| 1 | 统一入口 `parse_file` / `parse_bytes` / `parse`（`app/parsers/registry.py`），按扩展名选解析器，魔数校验 | 契约"扩展名 + 魔数"双校验，PDF `%PDF`、DOCX `PK\x03\x04` |
| 2 | 长度单位 = **字符**（`len(str)`），不是模型 token | 架构文档用字符数定义所有块参数；不下载 tokenizer、不调模型 |
| 3 | 清洗默认 `preserve_paragraphs=True`（保留空行），`False` 时严格 C3 折叠单换行 | 与架构 C3「连续空白→单个换行」存在歧义；保留段落结构更利于后续切分，可开关切换，**需队长确认** |
| 4 | 清洗偏移用 `offset_map`（清洗后每字符→原文字符下标），`map_span` 映射区间 | 满足"偏移变化需明确原文位置对应策略" |
| 5 | 代码块 `code=True` 保留缩进与行内空白，仅去行尾空白 | 保护代码/公式；与 C3 不冲突 |
| 6 | PDF 无文本层阈值 `<50` 字符 → `ParseNoTextLayerError` | 与 04 §2.3.1 一致，不伪造文本，不做 OCR |
| 7 | PDF 页眉页脚：仅统计每页首/末非空行，跨页重复率 ≥60%（至少 2 页且绝对页数 ≥ max(2, ceil(0.6*n))） | 04 §2.3.1/C4；不无条件删除 |
| 8 | DOCX/MD/TXT 不伪造页码（`page=None`、`page_count=None`、`page_number_available=False`） | 无稳定页码，来源定位用 `section`/`para_index` |
| 9 | `chunk_id = f"{version_id}_{chunk_index:05d}_{chunk_type}"`（完整 `version_id`，2026-12-20 最终接口兼容性修复时由 `[:8]` 改为完整值，避免前 8 位相同碰撞），`vector_id = chunk_id` | 03 §6.4 硬约束；`chunk_index` 全局递增、父子各自计数但共用序号空间（先父后子） |
| 10 | 父块 1600 字符、重叠 0；子块 400 字符、重叠 80、最小 80、最大 600 | 04 §2.5 与验收 AC-203/204；超长代码/表格父块单独成块 |
| 11 | 子块 `char_offset_*` 为清洗后全文绝对偏移，`relative_char_offset_*` 为父块内偏移 | 03 §3.5 字段要求 + 父块内定位 |
| 12 | 版本识别放 `app/parsers/versioning.py`（纯函数、不依赖 DB） | `app/services/version_service.py` 属队长共享目录，不得擅改；提供接口方案供队长接入 |
| 13 | 版本候选阈值：文本 0.75（高）/0.55（相似），名称相似 0.80；文本相似 = 0.5×difflib + 0.3×RapidFuzz.ratio + 0.2×token_set | 初值待队长校准；`requires_confirmation=True`、`is_auto_merge=False` 永不自动合并 |
| 14 | 精确保留既有 `public/` 目录；异常文件（加密/扫描/损坏/空/二进制）**不**提交，改为单测动态生成 | 避免仓库出现无法打开的坏文件；同时满足异常测试要求 |

---

## 6. 新增 / 修改文件

### 新增（backend/app）

| 文件 | 说明 |
| --- | --- |
| `backend/app/parsers/base.py` | `ParsedParagraph` / `ParsedWarning` / `ParsedDocument` / 异常体系 / `BaseParser` / `finalize_paragraphs` |
| `backend/app/parsers/pdf_parser.py` | `PdfParser`（pypdf，页码 1 基、段落启发式、页眉页脚、扫描件识别） |
| `backend/app/parsers/docx_parser.py` | `DocxParser`（标题层级、段落、列表、表格→Markdown、文档顺序、无页码） |
| `backend/app/parsers/markdown_parser.py` | `MarkdownParser`（markdown-it-py，标题/代码块/表格/列表/引用/链接文本/图片 alt） |
| `backend/app/parsers/text_parser.py` | `TextParser`（UTF-8/BOM/GB18030/UTF-16、CRLF、空行分段、行号与章节） |
| `backend/app/parsers/registry.py` | `parse_bytes` / `parse_file` / `parse` / `ParserRegistry` / 魔数与扩展名校验 |
| `backend/app/parsers/cleaner.py` | `clean_text` / `clean_paragraph` / `clean_document` / 页眉页脚与页码噪声 / `CleaningStats` / 偏移映射 |
| `backend/app/parsers/versioning.py` | `sha256_stream` / `sha256_bytes` / `normalize_file_name` / `extract_version_marker` / `FileRecord` / `compare_records` / `detect_version_relations` |
| `backend/app/rag/chunking/chunker.py` | `ChunkConfig` / `Chunk` / `ChunkResult` / `chunk_document` / `make_chunk_id` / `make_vector_id` |

### 修改（backend/app）

| 文件 | 变更 |
| --- | --- |
| `backend/app/parsers/__init__.py` | 导出全部公共接口 |
| `backend/app/rag/chunking/__init__.py` | 导出分块接口 |

### 新增（测试、样例、评估、文档）

| 文件 | 说明 |
| --- | --- |
| `backend/tests/unit/test_parsers.py` | 53 个用例（统一入口 + 四格式 + 版本识别） |
| `backend/tests/unit/test_cleaner.py` | 24 个用例 |
| `backend/tests/unit/test_chunker.py` | 30 个用例 |
| `backend/tests/unit/_parser_helpers.py` | 合成 PDF（UniGB-UCS2-H）/DOCX/ZIP/加密 PDF 生成器 |
| `sample-data/generate_samples.py` | 确定性生成 D01–D10 样例（固定核心属性与日期） |
| `sample-data/public/pdf/*.pdf` ×3 | 讲义/课件/精确重复课件 |
| `sample-data/public/docx/*.docx` ×2 | 实验指导、作业说明 |
| `sample-data/public/markdown/*.md` ×3 | 笔记 01/02（版本演进）、易混概念辨析（相似非版本） |
| `sample-data/public/txt/*.txt` ×2 | 笔记 01/02（精确重复） |
| `evaluation/scripts/build_parser_eval_dataset.py` | 解析样例并生成评估问题/证据草案（引用存在性校验） |
| `evaluation/datasets/v1/queries.jsonl` | 40 条查询草案 |
| `evaluation/datasets/v1/qrels.jsonl` | 62 行段落级证据（`chunk_id` 待回填） |
| `evaluation/datasets/v1/META.json` | 规模统计、split、状态 `draft` |
| `evaluation/datasets/v1/README.md` | 草案说明与待办 |
| `docs/ai-records/stage-06-parser-summary.md` | 本文件 |

### 修改（文档）

| 文件 | 变更 |
| --- | --- |
| `sample-data/README.md` | §7 当前状态、§7.1 样例清单、§8 清单勾选 |

未修改：`backend/pyproject.toml`、`backend/uv.lock`、任何 `api/core/models/schemas/services/llm/agent/frontend/docs/contracts` 文件、`.github/workflows`。未删除任何既有测试。

---

## 7. 发现的问题与冲突（需队长决定）

1. **分块模块归属冲突**：`docs/planning/task-backlog.md` T-306「父子块切分器」负责人写的是**队长**，输出 `backend/app/rag/chunker.py`；而阶段六提示词把父子分块交给队员 B。本次按提示词在 `backend/app/rag/chunking/` 实现独立模块，**未**改动 `backend/app/rag/chunker.py` 或其他算法文件（`chunker/fusion/retriever`）。请队长确认：是否由队长把该模块接入正式入库流水线，或调整任务归属。
2. **`team-division.md` 与提示词**：团队分工写"队员 B 不修改 `backend/app/rag/` 下算法文件"，提示词明确授权 `backend/app/rag/chunking/`。本次以提示词授权为准，仅新增该子包。
3. **版本识别位置**：架构文档与路线图把版本链协作放在 `app/services/version_service.py`（队长目录）。本次实现为 `app/parsers/versioning.py` 纯函数，未动 `services/`；需队长确认接入方式（是否调用 `compare_records` / `detect_version_relations`）、阈值与非自动合并策略。
4. **C3 清洗规则歧义**：默认保留空行（`preserve_paragraphs=True`），与"连续空白→单个换行"字面不一致，需确认正式默认值。
5. **`ai` 依赖无法安装**：`uv sync --extra dev --extra ai` 编译 `chroma-hnswlib==0.7.6` 失败（`error: Microsoft Visual C++ 14.0 or greater is required`），当前环境缺 MSVC 构建工具；因此 3 个依赖 `langgraph` 的既有测试文件无法收集（`ModuleNotFoundError: No module named 'langgraph'`），另 4 个健康检查用例因缺 `chromadb` 失败。**不是**本模块引入的问题，未安装 `embedding-local`，未改依赖文件。
6. **GitHub 网络**：`git ls-remote --heads origin feature/parser-ingestion` 两次失败（`RPC failed; curl 28 ... Could not connect to server` / `fatal: expected flush after ref listing`），**无法确认**远端是否已存在同名分支；未 push。
7. **`git clone` 退出码**：克隆输出走 stderr 导致 PowerShell 报告 exit 1，但目录与 origin 正常，已由后续 `git status`/`git log` 确认。

---

## 8. 修改过程摘要

1. 环境检查（OS/磁盘/Git/Python/uv/GitHub）→ 官方脚本安装 uv 0.14.0 → `uv python install 3.12` → clone → 切 `develop` ff-only → 确认基线 → 建 `feature/parser-ingestion`。
2. 读 AGENTS/CONTRIBUTING/README/pyproject/相关架构与计划文档。
3. `uv sync --extra dev --python 3.12`（临时镜像源）装锁定依赖。
4. 实现 `base.py` → `cleaner.py` → 四个解析器 → `registry.py` → `versioning.py` → `chunking/chunker.py` → 包 `__init__` 导出。
5. 写三套单测 + `_parser_helpers.py`；首次运行 8 个失败，逐一修复（见 §9.1）。
6. 写 `sample-data/generate_samples.py` 生成 10 个样例；更新 `sample-data/README.md`。
7. 写 `evaluation/scripts/build_parser_eval_dataset.py` 生成 40 查询 / 62 证据 / META / README。
8. Ruff 修复与格式化（`ruff check --fix`、`ruff format`）。
9. 回归测试与计数、`git status` / `diff --stat` 收集。

---

## 9. 测试与验证（真实执行结果）

### 9.1 本模块单测

```powershell
cd backend
uv run pytest tests/unit/test_parsers.py tests/unit/test_cleaner.py tests/unit/test_chunker.py -q -p no:warnings
# 107 passed in 0.62s  （2026-12-20 首次交付时结果；最终接口兼容性修复后见 §14，现为 138 passed）
```

> **注（2026-12-20 最终接口兼容性修复）**：本文件 §9 的数字为阶段六首次交付时的真实结果；本轮修复（完整 `chunk_id`、超长段/原子块/空段落 gap 来源偏移修复、偏移回归测试与兼容性入口测试）后，本模块三测试文件合计 **138 passed**（65+31+42），Ruff `check` 与 `format --check` 在 15 个相关文件上均通过。详见 `docs/ai-records/stage-06-parser-compatibility-summary.md`。

| 文件 | 数量 | 覆盖重点（首次交付时计数；修复后见 §14） |
| --- | --- | --- |
| `test_parsers.py` | 53 | 统一入口（扩展名/魔数/超限/空/损坏/registry/别名）、PDF（多页页码 1 基、中英文、空页警告、章节 section、页眉过滤、无文本层、短文本、加密、损坏）、DOCX（标题层级/段落/表格/列表/顺序/无页码/损坏/空）、MD（标题/代码块/表格/列表/引用/链接文本/图片 alt/行内代码/空/提示注入视为数据）、TXT（UTF-8/BOM/GB18030/UTF-16/CRLF/不可解码/二进制/空/行号标题）、版本识别（SHA-256 流式、异名精确重复、同名不同内容、版本候选、相似非版本、无关、批量报告、文件名规范化、不自动合并） |
| `test_cleaner.py` | 24 | 控制字符、全角空格、空白折叠、换行、段落保留/严格 C3、NFC、URL 开关、代码缩进、数学符号、空文本、统计、偏移映射、页眉重复检测与 60% 阈值、整篇清洗与不改入参 |
| `test_chunker.py` | 30 | 稳定 chunk_id（1000 次一致、格式、长度、唯一、不含模型名、非法参数）、父子关联、空/纯空白、确定性、版本变化 ID、index 唯一、章节边界、父块 ≤1600、子块 ≤600 与重叠、子块不跨父块、超长段拆分、无边界硬切、代码块原子、表格原子、来源元数据、跨页范围、content_hash、中英混合、配置校验、短尾、序列化 |

### 9.2 既有后端回归（受影响部分）

```powershell
uv run pytest -q -p no:warnings --ignore=tests/unit/test_agent_safety.py --ignore=tests/unit/test_budget_enforcement.py --ignore=tests/unit/test_minimal_agent.py
# 4 failed, 418 passed, 12 skipped in 41.66s
```

- 4 个失败全部因环境缺 `chromadb`（健康检查 `TestVectorStoreHealth` 2 个、`TestVectorStoreNoSideEffect` 2 个），与本次改动无关。
- 被 ignore 的 3 个文件在收集阶段因 `ModuleNotFoundError: No module named 'langgraph'` 失败（原因见 §7.5）。
- `tests/api` + `tests/integration`：`16 passed, 12 skipped`。
- **尚未执行**：基线（改代码前）在当前环境下的完整全量对照（因缺 ai 依赖无法得到 453 passed 的对照结果），故"未退化"只能对可运行子集而言。

### 9.3 代码质量

```powershell
uv run ruff check .          # All checks passed!
uv run ruff format --check . # 66 files already formatted
```

### 9.4 Git 状态

```powershell
git diff --stat   # 3 files changed, 180 insertions(+), 15 deletions(-)（仅 parsers/__init__.py、chunking/__init__.py、sample-data/README.md）
git status --short # 3 个已修改 + 26 个未跟踪（见 §6）
git branch --show-current # feature/parser-ingestion
```
`git diff -- backend/uv.lock` 为空。

---

## 10. 重要交互摘录（压缩记录，非逐字全文）

- 用户（队长提示词）要求：先查环境与克隆、读文档、再实现四格式解析 + 清洗 + 父子分块 + 重复/版本识别 + 合成样例 + 评估问题样例 + 测试；不得调用真实模型、不得改公共契约与锁定文件、不得 commit/push。
- 系统环境提示要求：本会话无图像工作台画布；审批策略为不询问；文件写入无限制。
- 本会话中用户一次简短消息（历史引用）："继续"。
- 关键取舍均在 §5 记录；未编造任何未实际运行的数据。

---

## 11. 未完成项 / 已知限制

| # | 项 | 说明 |
| --- | --- | --- |
| 1 | 无法安装 `ai` 依赖 | 缺 MSVC 构建工具编译 `chroma-hnswlib` → 3 个既有测试文件无法收集、4 个健康检查用例失败；需环境或安装方式确认 |
| 2 | 未在当前环境跑出全量基线对照 | 同上；未改基线测试的任何断言 |
| 3 | 评估标注未完成 | `queries.jsonl`/`qrels.jsonl` 为草案（`status=draft`），未双人独立标注、未算 Kappa、未冻结；`META.json` 版本 `v1-draft` |
| 4 | `chunk_id` 未回填 | qrels 中 `chunk_id` 为 `null`，需正式入库/切分后按"覆盖目标段落 ≥50% 字符"映射 |
| 5 | 版本识别阈值为初值 | 0.75/0.55/0.80 需队长校准；`normalize_file_name` 规则在真实文件名上未做人工复核 |
| 6 | 解析器仅覆盖设计文档指定的确定性启发式 | PDF 多栏不还原（`layout_risk=False` 未实测多栏真实文件）、不解析公式/图表、不做 OCR、DOCX 页眉页脚默认依赖正文（python-docx 遍历 body 不含 header/footer） |
| 7 | 同名远端分支未确认 | 网络失败，未 push |
| 8 | `sample-data` 内容审阅 | 样例为 AI 生成的自编合成内容，勾选"自编无抄袭"仍需学习者本人确认 |

---

## 12. 交接说明

- 本模块可被 `app/services/` 或队长入库流水线以纯函数方式调用：`parse_file → clean_document → chunk_document → compare_records / detect_version_relations`。
- 所有公共接口的真实签名与调用示例见验收报告；如队长需要 Python 类型定义文件，可直接参考 §6 表格与各模块 `__all__`。
- 本地成果保留在 `feature/parser-ingestion` 工作区，**未提交、未推送、未合并**，等待队长审核。
