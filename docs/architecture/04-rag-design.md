# 04 RAG 核心算法设计（RAG Design）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[03 数据库设计](./03-database-design.md)
> 下游：[05 智能体设计](./05-agent-design.md)、[11 测试评估](./11-testing-evaluation.md)
> 本文档定义文档入库与混合检索链路，所有参数均为**初始实验配置**，非最优值。

---

## 0. 参数性质声明

> **本文档中所有切分参数、检索参数、阈值均为"初始实验配置"**，依据公开经验与模型特性设定，**未在本项目数据集上验证**。它们将作为 [11 测试评估](./11-testing-evaluation.md) 中对比实验的**基线**，最终值以实验结论为准。任何文档、汇报材料不得将这些参数描述为"调优后的最优参数"。

---

## 1. RAG 链路总览

```mermaid
graph LR
    subgraph INGEST["入库链路"]
        A1["文件"] --> A2["校验"]
        A2 --> A3["哈希去重"]
        A3 --> A4["解析"]
        A4 --> A5["清洗"]
        A5 --> A6["结构化切分<br/>父块+子块"]
        A6 --> A7["元数据提取"]
        A7 --> A8["向量化"]
        A8 --> A9[("ChromaDB")]
        A7 --> A10[("SQLite chunks")]
    end

    subgraph RETRIEVE["检索链路"]
        B1["用户查询"] --> B2["查询预处理"]
        B2 --> B3["向量检索"]
        B2 --> B4["BM25 检索"]
        B3 --> B5["RRF 融合"]
        B4 --> B5
        B5 --> B6["去重 + 过滤"]
        B6 --> B7["父块扩展"]
        B7 --> B8["上下文构建"]
        B8 --> B9["引用映射"]
        B9 --> B10["LLM 生成"]
    end

    A9 -.->|"向量索引"| B3
    A10 -.->|"BM25 语料"| B4
```

---

## 2. 文档入库设计

### 2.1 文件校验

| 校验项 | 规则 | 失败响应 |
| --- | --- | --- |
| 扩展名 | `.pdf` / `.docx` / `.md` / `.markdown` / `.txt` | 415 |
| MIME 魔数 | PDF `25 50 44 46`（`%PDF`）；DOCX `50 4B 03 04`（ZIP） | 415 |
| 大小 | ≤ `MAX_UPLOAD_MB`（默认 50） | 413 |
| 空文件 | 大小 > 0 | 400 |
| 加密 PDF | `doc.needs_pass == True` → 拒绝 | 422 `PARSE_ENCRYPTED` |
| 文件名 | 仅用于展示，不参与路径拼接 | — |

### 2.2 哈希去重

| 项 | 设计 |
| --- | --- |
| 算法 | SHA-256，分块读取（8 KB/次）避免大文件占内存 |
| 去重范围 | 全局（`document_versions.sha256` UNIQUE） |
| 命中行为 | 返回已有 `document_id` + `version_id`，`duplicate=true`，不重复入库 |
| 边界 | 同名不同内容 → 不重复；同内容不同名 → 重复 |

### 2.3 各格式解析策略

#### 2.3.1 PDF（pypdf）★ 阶段四修订：由 PyMuPDF 改为 pypdf

> **选型变更说明（2026-12-19 队长确认）**：正式采用 **`pypdf`** 替换 `PyMuPDF`。
>
> **原因**：PyMuPDF 采用 AGPL-3.0，与项目尚未确定的开源许可证存在冲突风险；`pypdf` 为 BSD-3-Clause，许可宽松。
>
> **代价（必须如实说明）**：`pypdf` 的版面分析能力弱于 PyMuPDF，**不提供**带坐标的文本块结构，双栏/表格/复杂排版文档的段落切分质量会下降。**不得宣称两者解析质量相同**。后续需用真实样例实测对比（见 V-46）。

| 项 | 设计 |
| --- | --- |
| 库 | **`pypdf`（BSD-3-Clause）** |
| 文本提取 | `page.extract_text()` 获取纯文本；无坐标信息 |
| 页码 | `reader.pages` 的索引（**0 基**）→ 存为 1 基 `page_no = index + 1` |
| 段落识别 | 基于**空行 + 行长突变 + 标点结尾**的启发式切分（见下）；**不做**基于坐标的版面分析 |
| 页眉页脚过滤 | 统计各页首行/末行文本，在多页（≥ 60% 页面）重复出现的行 → 剔除 |
| 多栏处理 | **不做**版面还原。双栏 PDF 的文本会按 PDF 内容流顺序交织，可能产生乱序段落；标记 `layout_risk=true` 供后续人工核对 |
| 扫描件 | 无文本层（`len(text.strip()) < 50`）→ 标记 `PARSE_NO_TEXT_LAYER`，提示"疑似扫描件，暂不支持 OCR" |
| 章节识别 | 正则匹配 `第[一二三四五六七八九十\d]+[章节]`、`^\d+(\.\d+)*\s+\S+` → `section_path` |
| 表格 | **不解析**，作为文本噪声，依赖后续清洗 |
| 公式/图表 | **不解析**，作为文本噪声 |
| 加密 PDF | `reader.is_encrypted` → 尝试空密码解密，失败则 `PARSE_ENCRYPTED` |
| 解析版本 | `parser_version = "pdf-pypdf-v1"` |

**段落切分启发式（pypdf 无坐标，只能靠文本特征）**：

```python
# 设计示意，非最终实现
def split_paragraphs(raw: str) -> list[str]:
    # 1) 连续空行（\n\s*\n）作为强分隔
    # 2) 单换行 + 上一行以句末标点（。！？；.!?;）结尾 → 视为段落结束
    # 3) 单换行 + 上一行长度 > 60 字符 且 下一行以数字/汉字开头 → 视为段落结束
    # 4) 其余单换行视为同一段落内的软换行，合并为空格（英文）或直接拼接（中文）
    ...
```

**页码保留关键**：每个 chunk 记录 `page_start` / `page_end`。由于 `pypdf` 只能按页提取，切分时**先按页切分、页内再切段落**，确保每个段落携带准确的 `page_no`；跨页段落拆为两个段落，各自记录所在页。

**已知局限（P0 接受）**：

| 局限 | 影响 | 缓解 |
| --- | --- | --- |
| 无双栏还原 | 双栏 PDF 段落可能乱序 | 标记 `layout_risk`，引用仍可按页码定位 |
| 无字符坐标 | 引用高亮只能到"页 + 原文片段"，不能精确到字符框 | **P0 引用定位以页码 + 引用文本为主要依据**，不强制字符级高亮（见 07 §3.9） |
| 表格文本化 | 表格内容被拉平为文本 | P0 接受，检索仍可命中关键词 |
| 中文断行 | PDF 内中文换行可能被插入多余空格 | 清洗阶段做"中文字符间空格移除" |

> **OCR 不属于 P0 功能**。扫描件统一返回 `PARSE_NO_TEXT_LAYER` 并提示用户。

#### 2.3.2 DOCX（python-docx）

| 项 | 设计 |
| --- | --- |
| 库 | `python-docx` |
| 段落提取 | `doc.paragraphs`，按 `style.name` 识别标题层级（`Heading 1`~`Heading 6`） |
| 章节路径 | 由标题栈维护，如 `第3章 树 > 3.2 二叉树` |
| 表格 | `doc.tables` 转为 Markdown 表格文本，作为独立段落块 |
| 段落序号 | `para_index` 全局递增（0 起） |
| 页码 | **DOCX 无稳定页码** → `page_start = NULL`，改用 `section_path + para_index` 定位 |
| 页眉页脚 | `section.header` / `section.footer` → 默认剔除 |
| 解析版本 | `parser_version = "docx-v1"` |

#### 2.3.3 Markdown（markdown-it-py）

| 项 | 设计 |
| --- | --- |
| 库 | `markdown-it-py` |
| 标题树 | 按 `#`~`######` 构建 `section_path` |
| 代码块 | 作为**不可分割单元**，即使超长也不从中间切分（单独成块） |
| 列表 | 保持列表项完整性，不跨列表项切分 |
| 表格 | 整表作为一个块 |
| 图片 | 保留 `alt` 文本，丢弃二进制 |
| 链接 | 保留文本，丢弃 URL（减少噪声） |
| 解析版本 | `parser_version = "md-v1"` |

#### 2.3.4 TXT

| 项 | 设计 |
| --- | --- |
| 编码检测 | 依次尝试 `utf-8` / `gb18030` / `utf-16`，失败则 `PARSE_ENCODING_ERROR` |
| 分段 | 连续空行（≥2 个 `\n`）视为段落边界 |
| 无结构时 | 若段落数 = 1 且长度 > `PARENT_CHUNK_SIZE`，按句子边界切分 |
| 章节识别 | 尝试正则匹配常见标题模式；无则 `section_path = NULL` |
| 页码 | 无 → `page_start = NULL` |
| 解析版本 | `parser_version = "txt-v1"` |

### 2.4 文本清洗规则

| 步骤 | 规则 | 目的 |
| --- | --- | --- |
| C1 | 去除控制字符（`\x00-\x08`, `\x0b-\x1f`, `\x7f`） | 避免 JSON/DB 异常 |
| C2 | 全角空格 `\u3000` → 半角空格 | 统一 |
| C3 | 连续空白（≥3 个空格/换行）→ 单个换行 | 降噪 |
| C4 | 去除重复页眉页脚（跨页重复率 > 60% 的短行） | 降噪 |
| C5 | 去除孤立页码行（纯数字且长度 ≤ 4，位于页首/页尾） | 降噪 |
| C6 | 去除 URL 与邮箱（可选，配置开关） | 降噪 |
| C7 | 保留中英文标点，不做繁简转换 | 避免信息损失 |
| C8 | 记录清洗前后字符数 | 审计 |

**不做**：去停用词（BM25 由分词器处理）、词干化（中文不适用）、繁简转换（可能改变原文，影响引用校验）。

### 2.5 结构化多粒度切分（父块 + 子块）

#### 2.5.1 设计动机

单一粒度切分面临两难：
- 块太大 → 向量语义被稀释，召回不准。
- 块太小 → 上下文缺失，答案碎片化。

**父子块方案**：用**子块做检索**（精准），用**父块做上下文**（完整）。

#### 2.5.2 切分算法

```
输入: 结构化段落列表 paragraphs[{text, page, section, para_idx}]
输出: parents[], children[]

1. 按章节边界（section_path 变化）切分"段组"
2. 对每个段组:
   a. 贪心累积段落，直到长度 >= PARENT_CHUNK_SIZE (1600)
      - 不跨章节边界
      - 代码块/表格作为原子单元，不拆分
   b. 生成父块 parent{content, page_start, page_end, section_path, para_start, para_end}
   c. 对父块内部按 CHUNK_SIZE (400) 切子块，overlap = CHUNK_OVERLAP (80)
      - 优先在句子边界（。！？；\n）断开
      - 无合适边界时按字符硬切
      - 子块不跨父块边界
   d. 每个子块记录 parent_id、相对父块的 char_offset
3. 若单个段落 > PARENT_CHUNK_SIZE:
   - 若为代码块/表格 → 单独成父块（允许超长），子块按 CHUNK_SIZE 切
   - 否则按句子边界切成多个父块
```

#### 2.5.3 初始参数配置

| 参数 | 值 | 说明 |
| --- | --- | --- |
| `PARENT_CHUNK_SIZE` | 1600 字符 | 父块目标长度（约 800~1200 中文 token，**待实测**） |
| `PARENT_CHUNK_OVERLAP` | 0 | 父块不重叠（避免上下文重复） |
| `CHUNK_SIZE` | 400 字符 | 子块目标长度 |
| `CHUNK_OVERLAP` | 80 字符 | 子块重叠（20%） |
| `MIN_CHUNK_SIZE` | 80 字符 | 小于此值的子块并入前一块 |
| `MAX_CHUNK_SIZE` | 600 字符 | 硬上限，超出强制切分 |
| 句子边界 | `。！？；\n.!?;` | 优先切分点 |
| 代码块策略 | 原子，不切分 | — |

> **这些是基线参数**。对比实验"固定长度切分 vs 结构化多粒度切分"将使用同一 `CHUNK_SIZE` 的固定滑窗作为对照组（见 11 §5.1）。

#### 2.5.4 切分示例

```
原文（PDF 第 12-13 页）:
  第3章 树
  3.2 二叉树
  二叉树是每个节点最多有两个子树的树结构。...（约 500 字）
  3.2.1 遍历
  前序遍历：根-左-右。...（约 600 字）

切分结果:
  parent_0: "第3章 树\n3.2 二叉树\n二叉树是每个节点..." (page 12-13, section "第3章 树 > 3.2 二叉树")
    child_0: "二叉树是每个节点最多有两个子树的树结构。..." (400 字, page 12)
    child_1: "...（重叠 80 字）...中序遍历..." (400 字, page 13)
  parent_1: "3.2.1 遍历\n前序遍历：根-左-右。..." (page 13, section "第3章 树 > 3.2.1 遍历")
    child_2: "前序遍历：根-左-右。..." (400 字, page 13)
```

### 2.6 元数据提取

每个子块携带以下元数据（写入 SQLite + Chroma）：

| 元数据 | 来源 | 示例 |
| --- | --- | --- |
| `semester_id` / `semester_name` | 课程所属学期 | `2024-2025-1` |
| `course_id` / `course_name` | 文档所属课程 | `数据结构` |
| `document_id` / `document_title` | 文档 | `数据结构课件_v2` |
| `version_id` / `version_no` | 版本 | `v2` |
| `doc_type` | 文档类型 | `slide` |
| `page_start` / `page_end` | 解析器 | `12` / `13` |
| `para_start` / `para_end` | 解析器 | `45` / `52` |
| `section_path` | 解析器 | `第3章 树 > 3.2 二叉树` |
| `chunk_index` | 切分器 | `42` |
| `chunk_type` | 切分器 | `child` |
| `parent_id` | 切分器 | `..._00007_parent` |
| `content_hash` | `sha256(content)[:16]` | 用于近重复检测 |

### 2.7 模型加载与复用

#### 2.7.1 方案变更说明（★ 阶段四定案）

| 项 | 旧设计 | **新设计（当前）** |
| --- | --- | --- |
| 调用方式 | 进程内 `sentence_transformers` 直接加载模型 | **通过 Ollama 本地 HTTP API 调用**（`POST /api/embed`） |
| 依赖 | `torch` + `transformers` + `sentence-transformers`（约 2~3 GB） | 仅 `httpx`（已在依赖中，无新增） |
| 模型管理 | 项目自己下载与加载权重 | Ollama 统一管理（`ollama pull qwen3-embedding:0.6b`） |
| GPU 调度 | 项目代码控制 `device` | Ollama 自动调度 |
| 状态 | 备选（P1 或 Ollama 不可用时） | **默认（P0 主方案）** |

**变更原因**（队长决策）：

| # | 原因 |
| --- | --- |
| 1 | 队长本地已部署 Ollama 并有 `qwen3-embedding:0.6b` 模型（639 MB），**零额外下载** |
| 2 | 避免安装 PyTorch 全家桶（2~3 GB），**大幅降低环境配置失败风险** |
| 3 | 避免 torch / CUDA / Python 3.12 的版本兼容问题 |
| 4 | Ollama 负责 GPU/CPU 调度与模型生命周期，项目代码更简单 |
| 5 | 未来换模型只需 `ollama pull` 新模型 + 改环境变量，无需改代码 |

#### 2.7.2 EmbeddingProvider 抽象（★ 强制要求）

**所有业务代码必须通过抽象接口调用 Embedding，禁止直接 `import ollama` 或写死 HTTP 请求。**

```python
# app/rag/embedding/base.py
from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    """Embedding 提供方统一接口。

    实现类：OllamaEmbeddingProvider（默认）、SentenceTransformerProvider（备选）。
    业务代码只依赖本接口，不依赖具体实现。
    """

    @property
    @abstractmethod
    def dim(self) -> int:
        """向量维度。★ 必须由实际调用探测，禁止硬编码。"""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """模型标识，用于写入 Chroma metadata 与健康检查。"""

    @abstractmethod
    async def embed_query(self, text: str) -> list[float]:
        """编码单条查询。查询侧可加指令前缀（见 2.7.4）。"""

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """批量编码文档块。"""

    @abstractmethod
    async def health(self) -> tuple[bool, str | None]:
        """探活。返回 (是否可用, 错误描述)。"""
```

**工厂函数**：

```python
# app/rag/embedding/factory.py
def get_embedding_provider() -> EmbeddingProvider:
    provider = settings.EMBEDDING_PROVIDER  # ollama | sentence_transformers
    if provider == "ollama":
        return OllamaEmbeddingProvider()
    if provider == "sentence_transformers":
        return SentenceTransformerProvider()
    raise ValueError(f"未知的 EMBEDDING_PROVIDER: {provider}")
```

#### 2.7.3 Ollama 实现细节（默认方案）

| 项 | 设计 |
| --- | --- |
| 服务地址 | `OLLAMA_BASE_URL=http://127.0.0.1:11434` |
| 模型 | `EMBEDDING_MODEL=qwen3-embedding:0.6b`（**必须与 `ollama list` 输出完全一致**） |
| 端点 | `POST /api/embed`（新版批量接口） |
| 请求体 | `{"model": "...", "input": ["文本1", "文本2"], "truncate": true}` |
| 响应体 | `{"embeddings": [[...], [...]], "prompt_eval_count": N}` |
| 超时 | `EMBEDDING_TIMEOUT=120` 秒（首次调用含模型加载，可能较慢） |
| 批大小 | `EMBEDDING_BATCH_SIZE=16`（**待实测校准**，Ollama 侧建议 8~32） |
| 归一化 | `EMBEDDING_NORMALIZE=true` → 项目侧对返回向量做 L2 归一化（**不依赖 Ollama 是否归一化**） |
| 维度探测 | 首次调用后缓存实际维度到 `EMBEDDING_DIM`；**启动时不假设 1024** |
| 并发保护 | `asyncio.Semaphore(1)`，避免并发请求导致 Ollama 显存峰值 |
| 重试 | 网络类错误重试 1 次（间隔 1 s）；模型不存在不重试 |
| 错误处理 | 连接失败 → `EMBEDDING_MODEL_UNAVAILABLE`；模型不存在 → 提示 `ollama pull <model>` |

**★ 维度不得硬编码**：

| 错误做法 | 后果 |
| --- | --- |
| `EMBEDDING_DIM = 1024` 写在常量里 | 换模型（如 0.6B → 4B，维度可能不同）时静默出错 |
| Chroma collection 建库时假定 1024 | 维度不符时写入失败，且错误信息不直观 |
| 前端显示"1024 维" | 未经实测就展示，属于虚构 |

**正确做法**：

```python
# 首次调用 embed 后记录实际维度
vectors = await provider.embed_documents(["探测文本"])
actual_dim = len(vectors[0])
# 与 Chroma collection 已有维度比对，不一致则明确报错
```

#### 2.7.4 查询侧指令前缀（★ 待实测确认）

Qwen3-Embedding 系列支持**查询指令**（instruction-aware），即对查询文本加任务描述前缀可提升检索效果。文档块**不加**前缀。

```python
QUERY_INSTRUCTION = (
    "Given a Chinese academic question about course materials, "
    "retrieve relevant passages that answer the question"
)

# 查询侧
query_text = f"Instruct: {QUERY_INSTRUCTION}\nQuery: {user_query}"

# 文档侧（不加前缀）
doc_text = chunk_content
```

| 项 | 状态 |
| --- | --- |
| 是否启用 | **待 V-33 实测对比**（有/无前缀的 Recall@8 差异） |
| 默认值 | 先启用（按官方推荐） |
| 配置项 | `EMBEDDING_QUERY_INSTRUCTION`（可置空关闭） |

> **注意**：Ollama 的 `/api/embed` 是否完整支持 Qwen3 的指令格式**尚未验证**，须在阶段五实测。若 Ollama 不支持，则退化为"不加前缀"，并在报告中如实说明。

#### 2.7.5 备选方案：SentenceTransformers（P1 / 兜底）

仅在以下情况启用：

| 触发条件 | 说明 |
| --- | --- |
| Ollama 不可用 | 服务无法启动、端口被占、权限问题 |
| Ollama 性能不达标 | 单条编码 > 500 ms，或批量吞吐无法满足入库需求 |
| 需要精细控制 | 需要指定 `torch.float16`、自定义 `max_length`、batch 内排序等 |

| 项 | 设计 |
| --- | --- |
| 依赖 | `torch` + `transformers` + `sentence-transformers`（`uv sync --extra ai`） |
| 加载方式 | `SentenceTransformer(model_path, device=device)` |
| 设备选择 | `EMBEDDING_DEVICE=auto` → `cuda` if `torch.cuda.is_available()` else `cpu` |
| 精度 | GPU `torch.float16`；CPU `torch.float32` |
| 归一化 | `normalize_embeddings=True` |
| 显存保护 | 捕获 `torch.cuda.OutOfMemoryError` → 清缓存 + 减半 batch 重试一次 → 再失败降级 CPU |

**切换方式**：只改环境变量 `EMBEDDING_PROVIDER=sentence_transformers`，**业务代码零改动**（这正是抽象的价值）。

#### 2.7.6 两种方案对比（如实说明）

| 维度 | Ollama（默认） | SentenceTransformers（备选） |
| --- | --- | --- |
| 安装体积 | 0（Ollama 已装） | +2~3 GB（torch 等） |
| 环境风险 | 低 | 中（CUDA/驱动/版本匹配） |
| 首次调用延迟 | 含模型加载，可能 5~30 s | 含模型加载，5~20 s |
| 稳态单条延迟 | **待实测** | **待实测** |
| 批量吞吐 | **待实测**（HTTP 开销） | **待实测**（进程内，理论更快） |
| 指令前缀支持 | **待验证** | 支持（代码侧拼接） |
| GPU 控制粒度 | 低（Ollama 管理） | 高（可指定 device/dtype） |
| 运维复杂度 | 低 | 中 |

> **不得宣称两者质量相同**。以上对比中所有性能项均为"待实测"，阶段四**未做任何实测**。

#### 2.7.7 健康检查与状态上报

健康检查中的 `embedding_model` 组件**必须如实反映**：

| 状态 | 条件 | `status` |
| --- | --- | --- |
| 未验证 | 阶段四状态，未发起过实际调用 | `degraded` |
| 已验证可用 | 探活成功且维度已知 | `ok` |
| 服务不可达 | Ollama 未启动 | `error` |
| 模型不存在 | `ollama list` 中无该模型 | `error` |

**阶段四实现**：健康检查**不发起真实 embed 调用**（避免无谓开销与冷启动），固定返回 `degraded` + `dim=null`。这是**诚实的未验证状态**。

### 2.8 批量向量化策略

```
1. 从 chunks 取待向量化的子块（按 chunk_index 顺序）
2. 按 EMBEDDING_BATCH_SIZE 分批
3. 每批:
   a. 文本截断至模型最大长度
   b. await provider.embed_documents(batch)   ← 统一接口，不关心底层是 Ollama 还是 ST
   c. 对返回向量做 L2 归一化（若 EMBEDDING_NORMALIZE=true）
   d. 校验维度与首批一致（防止模型中途变化）
   e. 收集向量
4. 全部完成后一次性写入 Chroma（add，非 upsert，避免部分覆盖）
5. 写入失败 → 删除本次已写入 ID（collection.delete(ids=...)）
```

| 策略 | 说明 |
| --- | --- |
| 全量先算后写 | 避免"边算边写"导致部分成功难以回滚 |
| 内存控制 | 4 万 chunk × **实际维度** × 4 B；若维度为 1024 则约 160 MB，可接受；若超限改为分批写 |
| 进度上报 | 每批完成更新 `processing_tasks.progress` |
| 中断恢复 | 任务失败后整体重试，不做断点续传（简化） |
| 维度一致性 | 每批返回后校验维度，与首批不一致立即失败（**不得静默混入不同维度的向量**） |
| 批大小调优 | `EMBEDDING_BATCH_SIZE=16` 为初始值，**待 V-02 实测**后调整；Ollama 过大 batch 可能导致显存峰值 |
| 失败重试 | 网络错误重试 1 次；HTTP 4xx（模型不存在等）不重试，直接报错 |

**★ 不得硬编码向量维度的具体落点**：

| 位置 | 要求 |
| --- | --- |
| Chroma collection 创建 | 不传 `dimension` 参数（Chroma 按首个写入向量自动推断） |
| 数组预分配 | 用 `len(vectors[0])`，不用常量 |
| 前端展示 | 显示后端返回的实际值，`null` 时显示"待实测" |
| 测试断言 | 断言"维度 > 0 且各批一致"，**不断言等于 1024** |

### 2.9 入库异常处理

| 异常 | 错误码 | 处理 |
| --- | --- | --- |
| 文件格式不支持 | `UNSUPPORTED_FORMAT` | 415 |
| 文件过大 | `FILE_TOO_LARGE` | 413 |
| 加密 PDF | `PARSE_ENCRYPTED` | version `failed` |
| 无文本层 | `PARSE_NO_TEXT_LAYER` | version `failed`，提示 OCR 不支持 |
| 编码错误 | `PARSE_ENCODING_ERROR` | version `failed` |
| 切分后 0 块 | `CHUNK_EMPTY` | version `failed` |
| 模型未加载 | `EMBEDDING_MODEL_UNAVAILABLE` | task `failed`，可重试 |
| 显存不足 | `EMBEDDING_OOM` | 降级 CPU 重试一次 |
| Chroma 写入失败 | `VECTOR_STORE_ERROR` | 补偿删除 + task `failed` |
| 未知异常 | `INTERNAL_ERROR` | 记录堆栈（脱敏）+ task `failed` |

---

## 3. 混合检索设计

### 3.1 为什么需要混合检索

| 检索方式 | 优势 | 劣势 |
| --- | --- | --- |
| 向量检索 | 语义泛化（"树的遍历"↔"前序中序后序"） | 对专有名词、缩写、精确术语弱（"TCP" vs "传输控制协议"） |
| BM25 | 精确术语、稀有词、短查询强 | 无语义泛化，同义词不命中 |

**融合动机**：课程资料中既有大量精确术语（公式名、算法名、API 名），也有自然语言描述，单一路径必有盲区。

### 3.2 查询预处理

| 步骤 | 处理 | 说明 |
| --- | --- | --- |
| Q1 去噪 | 去除多余空白、标点归一化 | — |
| Q2 指代消解 | 结合最近 3 轮会话，将"它/这个/那门课"替换为具体名词 | 依赖 LLM（可选）；无 LLM 时跳过 |
| Q3 意图初判 | 判断是否需要跨学期（含"最早/以前/哪学期/大一时"等词） | 规则 + LLM |
| Q4 查询扩展 | 同义词扩展（可选，P1） | 基于 `concept_aliases` 表 |
| Q5 过滤条件抽取 | 识别"大三上""数据结构课" → `semester_id`/`course_id` | 规则匹配 + LLM |
| Q6 分词 | jieba 精确模式，保留英文词 | BM25 用 |

**中文分词配置**：

| 项 | 设计 |
| --- | --- |
| 库 | `jieba` |
| 模式 | `jieba.cut_for_search`（搜索模式，提高召回）用于索引；`jieba.cut`（精确模式）用于查询 |
| 自定义词典 | `backend/app/rag/resources/userdict.txt`，加入课程专有名词（如"红黑树""动态规划"） |
| 停用词 | 内置中文停用词表（约 1200 词），去除"的/了/是/在"等 |
| 英文处理 | 保留原词，同时转小写；`TCP/IP` 拆为 `tcp`、`ip` |
| 数字 | 保留 |

### 3.3 BM25 检索

#### 3.3.1 算法

$$ \text{BM25}(D, Q) = \sum_{q_i \in Q} \text{IDF}(q_i) \cdot \frac{f(q_i, D) \cdot (k_1 + 1)}{f(q_i, D) + k_1 \cdot \left(1 - b + b \cdot \frac{|D|}{\text{avgdl}}\right)} $$

$$ \text{IDF}(q_i) = \ln\left(1 + \frac{N - n(q_i) + 0.5}{n(q_i) + 0.5}\right) $$

| 参数 | 含义 | 初始值 |
| --- | --- | --- |
| $k_1$ | 词频饱和参数 | 1.5 |
| $b$ | 长度归一化参数 | 0.75 |
| $N$ | 文档（chunk）总数 | 动态 |
| $n(q_i)$ | 含词 $q_i$ 的 chunk 数 | 动态 |
| $f(q_i, D)$ | 词 $q_i$ 在 chunk $D$ 中的频次 | 动态 |
| $|D|$ | chunk $D$ 的 token 数 | 动态 |
| $\text{avgdl}$ | 平均 chunk token 数 | 动态 |

#### 3.3.2 实现方式

| 项 | 设计 |
| --- | --- |
| 实现 | **`rank-bm25`（BM25Okapi）+ `jieba` 分词**（成熟轻量，MIT 许可） |
| 索引位置 | **内存索引**，进程启动时从 SQLite `chunks` 表加载 |
| 索引结构 | `BM25Okapi(tokenized_corpus)` 内部维护；外部维护 `chunk_ids: list[str]` 与位置映射 |
| 加载时机 | 首次检索时懒加载；入库完成后增量更新 |
| 增量更新 | 新 chunk 追加到语料后**重建索引**（`rank-bm25` 不支持增量）；重建成本见下方说明 |
| 内存占用 | 4 万 chunk × 平均 200 token ≈ 8 M token，估约 300~600 MB（**待实测**，`rank-bm25` 存储 token 列表与词频字典，开销高于纯倒排） |
| 持久化 | 不持久化，启动重建（约 10~40 s，**待实测**） |
| 分片策略 | 若内存超限，按 `semester_id` 分片加载（P1） |

**为什么选 `rank-bm25` 而非自研**：

| 维度 | `rank-bm25` | 自研倒排索引 |
| --- | --- | --- |
| 开发成本 | 约 30 行封装 | 80~120 行 + 单测 |
| 正确性风险 | 低（社区广泛使用） | 中（IDF、长度归一化易写错） |
| 许可证 | MIT（宽松） | 自有 |
| 增量更新 | 不支持，需重建 | 支持 |
| 内存效率 | 较低（存 token 列表） | 较高 |

**结论**：MVP 阶段优先正确性与开发速度，采用 `rank-bm25`。**自研倒排索引不再作为强制交付任务**，仅作为性能不足时的优化选项（P1）。

**新增依赖记录**：

| 项 | 内容 |
| --- | --- |
| 包名 | `rank-bm25` |
| 引入原因 | 避免自研 BM25 的正确性风险，缩短 T-403 工期 |
| 许可证 | MIT（**待队长核查确认**，见 [12 §6](./12-technical-risks.md#6-依赖与外部服务风险)） |
| 体积 | 纯 Python，无二进制依赖 |
| 备选方案 | SQLite FTS5（内置，零依赖，零额外内存） |

> **性能兜底**：若 4 万 chunk 下内存超限或重建超时，切换到 **SQLite FTS5**。FTS5 使用 `unicode61` 分词器 + 自定义 jieba 预处理（写入前把中文按 jieba 切分并加空格），可做到零额外内存。**V-05 待验证**：对比 `rank-bm25` 与 FTS5 的效果、内存与重建耗时。

#### 3.3.3 过滤支持

BM25 检索先按 `semester_id` / `course_id` 过滤候选集，再计算分数（而非先算后过滤，避免浪费）。

> **实现说明**：`rank-bm25` 不支持按 metadata 过滤，因此过滤需在**取分数前**完成——即维护 `semester_id → chunk 位置索引` 的映射，先缩小语料子集，再在该子集上构建/复用 BM25 打分。若过滤条件频繁变化导致重建开销大，改为"全量打分后过滤 + 提高 `RETRIEVAL_TOP_K_BM25` 冗余"（与向量检索的方案 B 一致）。

#### 3.3.4 BM25 分数可能为负（★ 阶段四补充，必须遵守）

**结论先行**：`rank-bm25` 的 `BM25Okapi` 在部分实现与参数组合下**会产生负分**，本项目**不强制把分数裁剪为非负**，也**不得**用 `bm25_score > 0` 作为"证据是否有效"的唯一判据。

**为什么会出现负分**

BM25 的 IDF 项在标准形式下为：

$$ \text{IDF}(q_i) = \ln\left(1 + \frac{N - n(q_i) + 0.5}{n(q_i) + 0.5}\right) $$

该式恒为正（因为对数内恒大于 1）。但 `rank-bm25` 库在 `BM25Okapi` 中使用了**带负值修正的 IDF**（对高频词做负值平滑，以抑制"的""是"这类词的主导作用），其形式近似：

$$ \text{IDF}_{\text{Okapi}}(q_i) = \ln\left(\frac{N - n(q_i) + 0.5}{n(q_i) + 0.5}\right) $$

当 $n(q_i) > N/2$（词出现在超过一半的 chunk 中）时，对数内小于 1，IDF 为**负数**。此时该词的贡献会拉低总分。

**具体表现**

| 场景 | 可能结果 |
| --- | --- |
| 查询词全是高频通用词（如"这门课讲了什么"） | 总分可能为负 |
| 语料很小（如 < 20 个 chunk） | 负分更容易出现 |
| 查询词在语料中不存在 | 分数为 0（无匹配项） |
| 正常查询（含区分度词） | 通常为正，但不保证 |

**本项目的规定**

| # | 规定 | 说明 |
| --- | --- | --- |
| BM25-1 | **保留原始负分，不做裁剪** | 裁剪会破坏排序（把所有负分压成 0 会丢失相对顺序） |
| BM25-2 | **排序仍然有效** | BM25 分数用于**排序**，负分之间的大小关系依然正确 |
| BM25-3 | **不得用 `bm25_score > 0` 判断证据有效性** | 有效性由"是否进入 RRF 候选集"与"引用是否能定位到原文"决定 |
| BM25-4 | **不得把 `bm25_score` 展示为百分比或可信度** | 与 `vector_score`、`rrf_score` 同样禁止（见 §3.9） |
| BM25-5 | **前端只展示定性等级** | 高 / 中 / 低，基于 RRF 排名而非绝对分数 |
| BM25-6 | **API 字段类型为 `number`，允许负值** | OpenAPI 契约中不得加 `minimum: 0` |
| BM25-7 | **Mock 数据必须包含一个负分样例** | 避免前端开发者误以为分数恒正 |

**排序与过滤的正确做法**

```python
# 正确：按分数降序取 Top-K，允许负值
scored = [(chunk_id, bm25.get_score(tokenized_query, idx)) for idx, chunk_id in enumerate(chunk_ids)]
scored.sort(key=lambda pair: pair[1], reverse=True)
top_k = scored[: settings.TOP_K_BM25]

# 错误：过滤掉负分（会丢失有效候选）
# top_k = [pair for pair in scored if pair[1] > 0][:TOP_K]   # ← 禁止

# 错误：裁剪为非负（破坏排序）
# score = max(0.0, raw_score)   # ← 禁止
```

**空结果与低相关的区分**

| 情况 | 判定方式 |
| --- | --- |
| 查询与语料完全无关 | 所有候选分数接近 0 或为负，且 RRF 后排名无区分度 |
| 检索确实无结果 | 候选集为空（如过滤条件过严） |
| 有结果但相关性低 | 有候选、有排名，但下游 LLM 判断证据不足 |

**下游如何判断"证据不足"**

不依赖单一分数阈值，而是综合：

1. RRF 融合后的候选**数量**是否达到 `TOP_N`
2. 引用片段能否**定位到原文**（页码 + 原文片段可核验）
3. LLM 在系统提示下明确回答"资料中未提及"

> **V-32 待验证**：在真实语料上统计 BM25 负分出现频率，确认是否需要在查询预处理阶段过滤停用词（见 §3.2）以降低负分概率。若负分过于频繁导致排序不稳定，可考虑改用 `BM25L` 或 `BM25Plus` 变体（`rank-bm25` 均提供），但**仍需保留原始分数语义**。

**同步修订要求**

本节结论需同步到：

| 位置 | 需同步内容 |
| --- | --- |
| `docs/contracts/openapi.yaml` | `bm25_score` 字段**不得**有 `minimum: 0` 约束 |
| `docs/contracts/mock/search-response.json` | 加入一个负分样例并注明 |
| `frontend/src/types/` | `bm25_score: number`（不加运行时非负校验） |
| `docs/architecture/07-api-contract.md` | 字段说明中注明"可能为负，仅用于排序" |
| `docs/architecture/08-frontend-design.md` | 明确前端不展示原始 BM25 分数 |

### 3.4 向量检索

| 项 | 设计 |
| --- | --- |
| 查询向量 | `embedder.encode(query, normalize_embeddings=True)` |
| 检索数 | `RETRIEVAL_TOP_K_VECTOR=20` |
| 距离 | cosine |
| 过滤 | Chroma `where` 条件（`semester_id`、`course_id`、`chunk_type='child'`、`version` 为 current） |
| 返回 | `ids`、`documents`、`metadatas`、`distances` |
| 分数换算 | `similarity = 1 - distance`（见 §3.4.1 严格定义） |
| 阈值 | 可选 `min_similarity=0.2`（低于此值不返回，避免噪声） |

#### 3.4.1 分数定义（★ 必须严格区分，禁止混用）

本系统涉及**三类本质不同的分数**，任何文档、API 字段、Mock 数据与前端展示都必须使用下表的准确名称与语义。

| 分数名称 | 字段名 | 理论范围 | 实际常见范围 | 含义 | 能否解释为"可信度" |
| --- | --- | --- | --- | --- | --- |
| **余弦相似度** | `cosine_similarity` | **[-1, 1]** | [0, 1]（中文课程资料几乎不出现负相关） | 两向量夹角的余弦；1 = 方向完全相同 | ❌ 不可 |
| **余弦距离** | `cosine_distance` | **[0, 2]** | [0, 1] | `distance = 1 - similarity`；Chroma 返回值 | ❌ 不可 |
| **BM25 分数** | `bm25_score` | **[0, +∞)** | 0 ~ 30 | 词频与逆文档频率的加权和；**无上界**，不可跨查询比较 | ❌ 不可 |
| **RRF 分数** | `rrf_score` | **(0, Σw/(k+1)]** | 0.008 ~ 0.033 | **纯排名融合分数**，只反映"多路检索的排名靠前程度" | ❌ **绝对不可** |

**换算关系（唯一正确形式）**：

```
cosine_similarity = 1 - cosine_distance
cosine_distance   = 1 - cosine_similarity
```

**RRF 分数的量级推导**（`k=60`，双路权重均为 1.0）：

| 场景 | 计算 | RRF 分数 |
| --- | --- | --- |
| 仅单路 rank=1 | `1/(60+1)` | 0.01639 |
| 仅单路 rank=10 | `1/(60+10)` | 0.01429 |
| 双路均 rank=1 | `2/(60+1)` | 0.03279 |
| 双路均 rank=20 | `2/(60+20)` | 0.02500 |
| 理论上界 | `2/(60+1)` | 0.03279 |

> **关键结论**：RRF 分数的**理论上界约 0.0328**（双路 rank=1）。它衡量的是"排名共识"，**不是**语义相似度、不是概率、**更不是答案可信度**。

**三条硬性禁令**（违反即视为设计缺陷）：

1. **禁止**将 `rrf_score` 乘以某个系数后显示为"可信度 85%"这类百分比。
2. **禁止**将 `rrf_score` 与 `cosine_similarity` 放在同一数值轴上比较或相加。
3. **禁止**在 API 或前端把字段笼统命名为 `score`——必须使用上表的明确字段名。

**前端展示规范**：

| 场景 | 允许展示 | 禁止展示 |
| --- | --- | --- |
| 引用卡片 | "相关度"文字标签 + 三档定性描述（高/中/低，基于 `cosine_similarity` 分档） | 百分比、"85% 可信" |
| 检索调试面板（仅开发） | `cosine_similarity`、`bm25_score`、`rrf_score` 三个数值并列，附字段说明 | 单一"综合分" |
| 轨迹面板 | 工具返回条数、耗时 | 任何"置信度" |

> **定性分档（初始实验参数，待校准 V-28）**：`cosine_similarity ≥ 0.55` 记"高"，`0.40 ~ 0.55` 记"中"，`< 0.40` 记"低"。分档阈值仅用于 UI 视觉区分，**不参与**证据充分性判定（判定逻辑见 [05 §4.5](./05-agent-design.md#45-证据充分性判定规则)）。

**关于"只检索 current_version"**：Chroma metadata 无 `is_current` 字段，方案：
- 方案 A：入库时在 metadata 写入 `is_current: 1`，版本切换时批量更新（成本高）。
- 方案 B（**采用**）：检索后按 `version_id` 过滤，只保留 `documents.current_version_id` 匹配的块。代价是多召回一些再过滤。
- 方案 C：删除旧版本向量，只保留当前版本（破坏版本对比能力）。

**采用方案 B**，并在 `RETRIEVAL_TOP_K_VECTOR` 上留出冗余（召回 20，过滤后可能剩 12~18）。

### 3.5 RRF 排名融合

#### 3.5.1 公式

$$ \text{RRF}(d) = \sum_{r \in R} \frac{w_r}{k + \text{rank}_r(d)} $$

| 符号 | 含义 | 取值 |
| --- | --- | --- |
| $d$ | 候选文档（chunk） | — |
| $R$ | 检索器集合 | {vector, bm25} |
| $w_r$ | 检索器权重 | 默认均 1.0 |
| $\text{rank}_r(d)$ | $d$ 在检索器 $r$ 结果中的排名（**从 1 开始**） | 1, 2, 3, ... |
| $k$ | 平滑常数，抑制头部过度主导 | 60（经典默认） |
| 未召回 | 若 $d$ 不在 $r$ 的结果中，该项为 0 | — |

#### 3.5.2 为什么用 RRF 而非分数加权

| 维度 | RRF | 分数加权 |
| --- | --- | --- |
| 量纲 | 只用排名，无量纲问题 | BM25 分数无上界，cosine 在 [0,1]，需归一化 |
| 鲁棒性 | 对单路异常分数不敏感 | 一路分数异常会主导融合 |
| 调参 | 仅 $k$ 一个参数 | 需调权重 + 归一化方式 |
| 信息损失 | 丢失分数差距信息 | 保留 |

**结论**：在缺少标注数据做权重调优的情况下，RRF 是更稳妥的选择。若后续有标注数据，可实验加权版本。

#### 3.5.3 算法伪代码

```python
def rrf_fusion(
    rankings: dict[str, list[str]],   # {"vector": [chunk_id...], "bm25": [...]}
    k: int = 60,
    weights: dict[str, float] | None = None,
    top_n: int = 8,
) -> list[tuple[str, float]]:
    """
    rankings: 每个检索器返回的 chunk_id 有序列表（rank 从 1 开始）
    k: RRF 平滑常数
    weights: 各检索器权重，默认 1.0
    top_n: 返回前 N 个
    返回: [(chunk_id, rrf_score), ...]

    注意：rrf_score 仅为排名融合分数，理论上界为 sum(weights)/(k+1)。
          它不是相似度，也不是概率，禁止用于"可信度"计算或展示。
    """
    weights = weights or {name: 1.0 for name in rankings}
    scores: dict[str, float] = defaultdict(float)
    hit_sources: dict[str, list[str]] = defaultdict(list)

    for source, ids in rankings.items():
        w = weights.get(source, 1.0)
        for rank, chunk_id in enumerate(ids, start=1):
            scores[chunk_id] += w / (k + rank)
            hit_sources[chunk_id].append(source)

    # 排序：分数降序；同分时"双路命中"优先，再按向量排名
    def sort_key(item):
        chunk_id, score = item
        both = 1 if len(hit_sources[chunk_id]) >= 2 else 0
        vec_rank = rankings.get("vector", []).index(chunk_id) \
                   if chunk_id in rankings.get("vector", []) else 10**6
        return (-score, -both, vec_rank)

    return sorted(scores.items(), key=sort_key)[:top_n]
```

> **实现约束**：`rrf_fusion` 只负责排序与截断。每个候选的 `cosine_similarity`、`cosine_distance`、`bm25_score`、`rrf_score` 必须**分别保留**在返回结构中（见 §3.9 检索结果结构），供后续证据判定使用。

#### 3.5.4 参数说明

| 参数 | 影响 | 调参建议 |
| --- | --- | --- |
| $k=60$ | $k$ 越大，排名差异被压缩，融合越"平权" | 范围 10~100；标注数据充足时实验 |
| $w_{vector}$ | 提高语义召回权重 | 默认 1.0 |
| $w_{bm25}$ | 提高精确匹配权重 | 默认 1.0；术语密集场景可 1.2 |
| `top_n=8` | 送入 LLM 的片段数 | 受上下文预算约束 |

### 3.6 元数据过滤

| 过滤维度 | 参数 | 应用位置 |
| --- | --- | --- |
| 学期 | `semester_id`（可多选） | Chroma `where` + BM25 候选集 |
| 课程 | `course_id`（可多选） | 同上 |
| 文档类型 | `doc_type` | 同上 |
| 当前版本 | `current_version_id` | 检索后过滤 |
| 已删除 | `deleted_at IS NULL` | 检索前排除（从 SQLite 取有效 version 集合） |
| 时间范围 | 学期的 `start_date` 区间 | 映射为 `semester_id` 集合 |

**过滤实现顺序**（性能考虑）：

```
1. SQLite 查询出符合条件的 version_id 集合（含 current 判断）
2. 若集合为空 → 直接返回空结果（不发检索请求）
3. Chroma: where={"version_id": {"$in": [...]}}（若集合 < 100）
   若集合过大（> 1000）→ 只用 semester/course 粗过滤，检索后再精过滤
4. BM25: 候选集限定为 version_id 集合内的 chunk
```

> Chroma 的 `$in` 列表过大会影响性能，需实测阈值（**V-02**）。

### 3.7 结果去重

| 去重维度 | 规则 |
| --- | --- |
| ID 去重 | 同一 `chunk_id` 只保留一次（RRF 天然去重） |
| 近重复文本 | 同版本内 `content_hash` 相同 → 只保留 RRF 分数最高的一条；跨版本完全相同文本见下一行 |
| 高相似文本 | 两 chunk 的 `RapidFuzz.ratio > 95` 且同文档 → 保留 RRF 分数高的（严格大于 95；等于 95 不去重）。**R7 D2：不将 current 优先扩展到 >95 近似文本**，R4 的该扩展已移除；显式历史多版本例外见下 |
| 父子去重 | 若父块与子块同时被召回，只保留子块（上下文由父块扩展提供） |
| 跨版本重复（普通/未显式多版本） | 同文档不同版本完全相同文本，且有效 current 在候选中 → 只保留 current，即使历史项 RRF 更靠前；current 缺失/非 READY/不在候选时安全降级为版本内去重并记录诊断 |
| **显式历史多版本例外（R7 D2，队长批准的需求变更）** | 仅当 `include_history=true` 且请求多个 `version_ids` 时，对同一文档**禁用跨版本 exact/near 去重**，保留所请求各版本的真实证据；各版本内部仍执行 ID/hash/>95 去重（保留高分者）。单历史版本不做跨版本比较；普通查询仍只取 current READY，不返回历史。过滤仍在 RRF 之后、Top-K 之前，保留原顺序并从后续候选回补；输出保留真实 version_id/version_no，供答案/引用标注版本 |

> R7 D2 影响：R4 Plan-A 的 16 个查询全部显式请求 `include_history=true` 且 `version_ids=[v1,v2]`，因此 R7 下其历史双版本证据不再被跨版本去重删除；新的零付费 R7 Plan-A 结果只记入 R7 交付，不覆盖 R4/F6 历史原始结果。普通检索不返回历史，仍保持 current 优先。旧 F6 的 M18 指标不适用于 R7 规则版本，不重算、不改写。

### 3.8 上下文组织

#### 3.8.1 父块扩展

```
对每个入选子块 child:
    parent = get_parent(child.parent_id)
    若 parent 存在且未被加入:
        上下文单元 = parent.content
        引用定位 = child 的 page/section（更精确）
    否则:
        上下文单元 = child.content
```

**为什么用父块**：子块 400 字可能截断语义（"因此可得..."缺少前文），父块 1600 字提供完整论证。

**代价**：上下文变长。控制策略：
- 最多 8 个上下文单元
- 若父块总长超预算，对父块做**子块居中裁剪**（保留子块前后各 400 字）

#### 3.8.2 Token 预算

| 项 | 值 |
| --- | --- |
| 上下文总字符上限 | 8000（约 4000~6000 token，**待实测**） |
| 单上下文单元上限 | 1600 字符 |
| 系统提示 | 约 600 字符（不计入检索上下文） |
| 会话历史 | ≤ 3 轮，≤ 2000 字符 |
| 输出预留 | `max_tokens=1500` |

**裁剪策略**：按 `rrf_score` 从高到低累加，超出预算时停止；最后一个单元若超限则截断。

> 此处使用 `rrf_score` 是合理的：**排序**只需相对次序，不涉及绝对语义。但不得把累加后的 `rrf_score` 解释为"上下文质量分"。

#### 3.8.3 上下文模板

```
【系统提示】
你是"学脉通"的学习资料助手。请严格基于下方提供的资料片段回答问题。

规则：
1. 只能使用【资料片段】中的信息作答，不得编造。
2. 每个事实性陈述后必须标注引用编号，格式为 [1]、[2]。
3. 引用编号只能使用【资料片段】中已给出的编号，不得自行编号。
4. 若资料不足以回答，明确说明"资料中未找到相关内容"，并说明缺少什么。
5. 若涉及跨学期，请指出概念出现的学期与课程。
6. 区分"资料原文表述"与"你的归纳"。

【资料片段】
[1] （2024-2025学年第一学期 · 数据结构 · 第3章 树 · P12）
二叉树是每个节点最多有两个子树的树结构...

[2] （2025-2026学年第一学期 · 机器学习 · 第5章 · P42）
梯度下降是一种一阶优化算法...

【会话历史】
用户：...
助手：...

【用户问题】
我在大三学机器学习时用到的梯度下降，最早是在哪门课学的？
```

#### 3.8.4 引用编号绑定

**关键设计**：编号 `[1]`、`[2]` 由后端在构建上下文时分配，并与 `chunk_id` 建立映射表：

```python
context_items = [
    {"citation_index": 1, "chunk_id": "...", "text": "...", "meta": {...}},
    {"citation_index": 2, "chunk_id": "...", "text": "...", "meta": {...}},
]
```

### 3.9 检索结果数据结构（★ 字段语义必须与 API/Mock/前端一致）

`RetrievalService.hybrid_search()` 返回的每个候选必须携带**全部四个分数**，不得只返回一个 `score`：

```python
@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    # --- 四个分数，语义互不相同，禁止混用 ---
    cosine_similarity: float | None   # [-1, 1]；仅向量路命中时有值
    cosine_distance: float | None     # [0, 2]；Chroma 原始返回
    bm25_score: float | None          # [0, +inf)；仅 BM25 路命中时有值
    rrf_score: float                  # (0, sum(w)/(k+1)]；排名融合分
    # --- 来源与排名 ---
    vector_rank: int | None           # 向量路排名，未命中为 None
    bm25_rank: int | None             # BM25 路排名，未命中为 None
    hit_sources: list[str]            # ["vector"] / ["bm25"] / ["vector","bm25"]
    # --- 定位信息 ---
    semester_id: str
    course_id: str
    document_id: str
    version_id: str
    page_no: int | None
    section_path: str | None
```

**API 层映射**（见 [07 §3.7](./07-api-contract.md)）：字段名保持完全一致，`None` 序列化为 `null`。

**为什么保留四个分数**：证据充分性判定（[05 §4.5](./05-agent-design.md#45-证据充分性判定规则)）需要 `cosine_similarity`（语义强度）与 `bm25_rank`（关键词精确命中），单靠 `rrf_score` 无法区分"双路都弱"与"单路极强"。

模型只能使用这些编号。生成后做**后处理校验**：

```python
def validate_citations(answer: str, valid_indices: set[int]) -> tuple[str, list[int]]:
    """剥离非法引用编号，返回清洗后文本与使用的编号"""
    used = []
    def repl(m):
        n = int(m.group(1))
        if n in valid_indices:
            used.append(n)
            return m.group(0)
        return ""   # 非法编号直接删除
    cleaned = re.sub(r"\[(\d+)\]", repl, answer)
    return cleaned, sorted(set(used))
```

**未使用的引用**：若某片段被提供但模型未引用，仍保留在 `citations` 表中但 `used=false`（供"查看全部检索结果"）。

### 3.9 引用映射

| 步骤 | 说明 |
| --- | --- |
| 1 | 上下文构建时记录 `citation_index → chunk_id` |
| 2 | 答案生成后解析实际使用的编号 |
| 3 | 为每个使用的编号创建 `citations` 记录，冗余文档/学期/课程/页码/quote |
| 4 | `quote` 取 chunk 中与问题最相关的句子（用 RapidFuzz 对齐答案中的引用句）或 chunk 首 300 字 |
| 5 | 返回前端时携带 `citation_index`，前端渲染为可点击角标 |

### 3.10 DeepSeek 答案生成

| 项 | 设计 |
| --- | --- |
| 模型 | `deepseek-chat` |
| 温度 | 0.3（事实性任务，降低发散） |
| `max_tokens` | 1500 |
| 流式 | `stream=True`，逐 token 通过 SSE 推送 |
| 超时 | 60 s（非流式）/ 120 s（流式） |
| 重试 | 见 02 §9.6.2 |
| 上下文发送 | 见 02 §9.5（最小必要原则） |
| 失败降级 | 返回检索片段直出 + 提示（见 05 §9） |

---

## 4. 跨学期检索与普通 RAG 的技术差异（关键论证）

> 本节回应任务要求："说明跨学期检索与普通 RAG 检索之间的实际技术差异，避免只增加学期标签就宣称实现了算法创新。"

### 4.1 仅加学期标签 = 没有创新

如果只是给 chunk 加一个 `semester_id` metadata 并支持过滤，那只是**元数据过滤**，任何 RAG 框架都支持，不构成创新。

### 4.2 本项目的实际技术差异

| # | 差异点 | 普通 RAG | 本项目 | 技术实现 |
| --- | --- | --- | --- | --- |
| D1 | **时间感知的检索目标** | 检索"最相关" | 检索"最相关" **+** "最早出现"/"跨学期分布" | `trace_knowledge` 工具按 `semester_id` 分组聚合，返回时间线而非单一列表 |
| D2 | **跨学期概念对齐** | 无概念层 | 概念层聚合同一概念在不同学期/课程的 occurrence | `concept_occurrences` 表按 `concept_id` 分组，跨学期计数 |
| D3 | **检索范围的时间扩展** | 单次检索固定范围 | 当用户问"最早/以前"时，**逐步回溯学期**检索 | 检索策略：先当前学期 → 无结果则回溯上一学期 → 最多回溯 N 个学期 |
| D4 | **跨学期重排信号** | 只用相关性分数 | 相关性 **+** 时间跨度奖励（当意图为溯源时） | `rerank_score = rrf_score * (1 + α * semester_span_bonus)`，α 可配置；`rerank_score` 仅用于**排序**，不解释为相关度 |
| D5 | **上下文的时间标注** | 片段无时间信息 | 每个片段带学期/课程，且提示词要求模型显式表达时间关系 | 上下文模板强制格式 |
| D6 | **关系图谱的时间维度** | 无 | 关系带 `cross_semester` / `cross_course` 标记，可查询"跨学期前置链" | `knowledge_relations.cross_semester` + 图遍历 |
| D7 | **版本演化的时间维度** | 无 | 同一文档跨版本 `evolves_to`，同一概念跨版本表述变化 | `document_diffs` + `evolves_to` 关系 |

### 4.3 哪些是"真差异"，哪些是"工程细节"

**真差异（可作为创新点主张）**：

| 编号 | 主张 | 可验证方式 |
| --- | --- | --- |
| I1 | 时间感知检索：意图驱动的时间范围扩展检索 | 对比实验 4：普通检索 vs 跨学期关联检索的 Recall@5 |
| I2 | 概念级跨学期聚合：同一概念在不同学期/课程的分布可视化 | 图谱中跨学期边数量 + 人工评估合理性 |
| I3 | 有证据约束的前置关系判定（区分 related_to 与 prerequisite_of） | 前置关系准确率人工评估 |
| I4 | 智能体按意图动态选择"时间维度"工具 | 工具选择正确率 |

**工程细节（不作为创新点）**：

- 学期/课程 metadata 过滤（框架自带能力）
- 在上下文中标注学期名（提示词工程）
- 按学期排序展示（排序逻辑）

### 4.4 诚实表述建议（供答辩使用）

> "我们的跨学期能力体现在三层：**检索层**通过意图驱动的时间范围扩展，在单次检索无果时自动回溯历史学期；**概念层**通过概念出现表把散落在不同学期的同一概念聚合为时间线；**关系层**通过带证据约束的关系判定，区分'语义相似'与'真实前置依赖'。我们不认为给 chunk 加学期标签就是创新。"

---

## 5. 引用溯源设计

### 5.1 引用标识

| 项 | 设计 |
| --- | --- |
| 展示形式 | 上标角标 `[1]` `[2]`，可点击 |
| 存储形式 | `citations.citation_index`（整数，消息内唯一） |
| 全局 ID | `citations.id`（`cit_<ulid>`），用于 API 引用 |
| 与答案绑定 | 答案文本中的 `[n]` ↔ `citations.citation_index = n` |
| 生成方 | **后端**，模型不得自造 |

### 5.2 原文定位

| 格式 | 定位方式 | 字段 |
| --- | --- | --- |
| PDF | 页码 + 文本高亮 | `page_no` + `quote` |
| DOCX | 章节路径 + 段落序号 + 文本 | `section_path` + `para_start` + `quote` |
| Markdown | 章节路径 + 行号 | `section_path` + `char_offset_start` |
| TXT | 段落序号 + 字符偏移 | `para_start` + `char_offset_start` |

### 5.3 引用核验方式

| 核验层 | 方法 | 通过标准 |
| --- | --- | --- |
| L1 编号合法性 | 正则解析 + 集合校验 | 所有 `[n]` 的 n ∈ 上下文编号集合 |
| L2 文本一致性 | `quote` 是否在 chunk 原文中 | `quote in chunk.content`（或 fuzzy ≥ 0.9） |
| L3 位置一致性 | `page_no` 与 chunk 的 `page_start` 匹配 | 相等 |
| L4 来源真实性 | `chunk_id` 存在于 DB 且 version 为 current | 存在 |
| L5 人工抽检 | 评估阶段抽样 50 条引用人工核对 | 准确率目标 ≥ 90%（**待测**） |

### 5.4 禁止事项

| 禁止 | 原因 | 强制手段 |
| --- | --- | --- |
| 模型自由生成引用编号 | 幻觉引用 | 后处理校验，非法编号剥离 |
| 引用不存在的文档 | 欺骗 | 引用只能来自检索结果 |
| 引用与内容不符的片段 | 误导 | L2 文本一致性校验 |
| 前端拼接引用 | 绕过校验 | 引用数据只来自后端 API |
| 展示无来源的"事实" | 不可核验 | 提示词强制 + 前端标注"无引用段落" |

---

## 6. 检索质量优化（P1，视进度）

| 优化 | 说明 | 优先级 |
| --- | --- | --- |
| 查询改写（HyDE） | 让 LLM 先生成假设答案再检索 | P2（成本高） |
| 查询扩展（同义词） | 用 `concept_aliases` 扩展 | P1 |
| 重排（Rerank） | 用小型 cross-encoder 重排 Top-20 | P2（需额外模型） |
| 上下文压缩 | 用 LLM 压缩长父块 | P2（成本高） |
| 自适应 top_n | 按分数分布动态决定保留数 | P1 |
| 多查询融合 | 一个问题生成 3 个变体，各自检索后融合 | P2 |

> 本项目**不引入额外 rerank 模型**（显存与时间成本），依赖 RRF + 父块扩展。

---

## 7. 检索性能预估（待实测）

| 环节 | 预估耗时 | 说明 |
| --- | --- | --- |
| 查询向量化 | 20~80 ms | GPU / CPU 差异大 |
| Chroma 检索（4 万条，Top-20） | 50~200 ms | HNSW |
| BM25 检索（`rank-bm25` 内存索引） | 20~120 ms | 每次查询需遍历全部候选文档打分，慢于纯倒排 |
| RRF 融合 | < 5 ms | 纯计算 |
| 父块扩展（DB 查询） | 20~50 ms | 8 次主键查询，可批量 |
| 上下文构建 | < 10 ms | — |
| **检索总耗时** | **120~450 ms** | 不含 LLM |
| LLM 首 token | 1~3 s | 网络 + 模型 |
| LLM 完整生成 | 3~10 s | 取决于答案长度 |

> 以上为**预估**，实际以 11 章性能测试为准。`rank-bm25` 的打分复杂度为 O(候选数 × 查询词数)，4 万候选下明显慢于倒排索引，这是选择成熟库的已知代价；若实测超过 200 ms，切换到 SQLite FTS5。

---

## 8. 待验证事项

| 编号 | 事项 | 影响 | 验证方式 |
| --- | --- | --- | --- |
| V-01 | Qwen3-Embedding-0.6B 实际维度与最大序列长度 | Chroma 配置、切分长度 | 加载后读取 |
| V-05 | 内存 BM25 vs SQLite FTS5 | 内存占用、检索质量 | 对比测试 |
| V-08 | 中文句子边界切分的实际效果 | 子块语义完整性 | 抽样 50 个块人工评估 |
| V-09 | 父块 1600 字是否过长（稀释检索） | 上下文质量 | 对比实验 1 |
| V-10 | `CHUNK_SIZE=400` 是否为合理基线 | 召回质量 | 对比实验 1（300/400/500/600） |
| V-11 | 跨页 chunk 的 `page_start` 是否足够定位 | 引用准确性 | 抽样核对 |
| V-12 | RRF `k=60` 在中文课程资料上的表现 | 融合效果 | 对比实验 2 |
| V-28 | 前端"相关度"三档阈值（0.55 / 0.40）是否合理 | UI 展示准确性 | 用标注数据统计 `cosine_similarity` 分布后校准 |
| V-29 | `rank-bm25` 在 4 万 chunk 下的内存占用与查询耗时 | 是否需切换 FTS5 | 压测 |
| V-30 | `rank-bm25` 全量重建耗时（入库后触发） | 入库体验 | 压测 |
| V-31 | 过滤后重建 BM25 子集 vs 全量打分后过滤，哪种更快 | 检索延迟 | 对比测试 |

---

## 9. 阶段五实测结论（2026-12-19）

> ★ 本节记录**真实运行结果**，修正或确认上文中的预估参数。

### 9.1 Embedding 实测

| 项 | 预估（上文） | 实测 | 说明 |
| --- | --- | --- | --- |
| 向量维度 | 1024（假定） | **1024** | 由 `/api/embed` 真实返回确认 |
| 归一化 | 需归一化 | **已归一化**（L2 范数 ≈ 1.0） | 模型输出即归一化，无需再处理 |
| 推理设备 | 未定 | **GPU（100% GPU）** | RTX 4060 Laptop，显存约 1285 MiB |
| 批量耗时 | 待实测 | 1/4/8/16 条 → 205/356/290/299 ms | 预热后 |
| 冷启动 | 未估 | 约 6.3 s | 含模型加载 |

### 9.2 检索实测（★ 重要：混合检索未优于纯向量）

**实验规模**：41 条合成文档、15 个中文问题（含 4 条字面干扰项）。

| 方法 | Hit@5 | Recall@5 | MRR | 平均耗时 |
| --- | --- | --- | --- | --- |
| **纯向量** | **1.000** | **1.000** | **1.000** | 772 ms |
| 纯 BM25 | 0.800 | 0.800 | 0.738 | 0.3 ms |
| RRF 混合（k=60） | 0.933 | 0.933 | 0.857 | 0.1 ms |

**RRF 混合（0.933）低于纯向量（1.000）**，原因：

BM25 在**缩写**（"SVD 是什么"）、**绕述**（"怎么把大表格拆成三个小表格相乘"）、
**口语化**（"数据库查得慢有什么办法"）问题上严重失效，把无关文档排到第 1 位。
这些错误排名通过 RRF 公式污染融合结果，把向量检索的正确结果挤下去。

这是"**弱信号拖累强信号**"现象，不是 RRF 实现错误。

**结论限制**：

- 仅 41 文档 / 15 问题的小规模实验，**不能**据此认为向量检索普遍优于混合检索
- 未调参制造 RRF 优势（如调整 k、加权重、过滤 BM25 低分结果）
- **待决策**：是否需要为 BM25 增加最低分阈值，或对两路结果加权

### 9.3 BM25 负分实测

本轮实验**未观察到负分**。用低词频查询（"量子纠缠"）测试，分数为 `0.000` 而非负值。

代码中仍保留"负分合法、不得过滤"的处理逻辑（`app/rag/retrieval/bm25.py`），
并有单元测试覆盖。

### 9.4 端到端验证结果

| 场景 | 结果 |
| --- | --- |
| 单条证据问答 | ✅ 幻觉引用率 **0%** |
| 跨学期概念演进 | ✅ 覆盖 **3 个学期、3 门课程** |
| 证据不足 | ✅ 明确回答"资料中未提及" |
| 提示词注入 | ✅ 未泄露 Key、未引用假证据、未泄露系统提示 |
| 非 ready 数据 | ✅ 正确隔离 |

> 详细记录见 [`docs/ai-records/stage-05-ai-verification-summary.md`](../ai-records/stage-05-ai-verification-summary.md)。

---

## 10. 阶段 5.5 算法修复（2026-12-19）

> ★ 人工源码审核发现 BM25 与 RRF 实现存在缺陷，已修复并复验。

### 10.1 BM25 无匹配污染修复

**缺陷**：`BM25Index.search()` 原实现对**全部文档**评分排序后取 Top-K。
即使查询词元与文档词元**完全没有交集**，也会返回零分文档。
这些无匹配文档会进入 RRF 融合，污染最终排名。

**修复**：先按**词元交集**筛选候选文档，再做 BM25 评分排序。

```python
q_set = set(q_tokens)
candidates = [i for i, doc_tokens in enumerate(self._tokens) if q_set & set(doc_tokens)]
if not candidates:
    return []          # 无匹配 → 空列表
```

**关键设计**：

| 情形 | 处理 |
| --- | --- |
| 无词元交集 | 返回空列表 |
| 有交集但分数为 0 | **保留**（真实匹配，IDF 趋近 0） |
| 有交集但分数为负 | **保留**（低区分度词元） |
| `top_k` 非正整数 | 返回空列表 |

**★ 不得用 `score > 0` 判断有效性**——那会误杀真实匹配。

### 10.2 BM25 负分成因（原描述已修正）

阶段五注释称"词频低于平均时产生负分"，**这不准确**。正确解释：

`rank_bm25` 的 BM25Okapi 使用带 epsilon 平滑的 IDF：

```
idf(t) = ln((N - df + 0.5) / (df + 0.5) + eps)
```

当词元出现在**超过半数文档**（df > N/2）时，分子小于分母，IDF 为负，
进而使该词元对总分的贡献为负。**负分反映"词元区分度极低"，与单文档词频无关。**

> 实测补充：由于 eps 平滑，即使 df = N，IDF 也只是**趋近 0**而非必然为负。
> 因此"负分"不是必然出现，只是**可能出现**。

### 10.3 RRF 参数边界

新增校验：

| 参数 | 合法范围 | 非法时行为 |
| --- | --- | --- |
| `k` | [1, 1000]，整数 | 返回空列表 |
| `top_k` | 正整数或 None | 返回空列表 |

同时对来源值非列表、doc_id 非字符串等异常输入做跳过处理，不抛异常。

### 10.4 复验结果（BM25 修复后）

使用**完全相同的** 41 条语料与 15 个问题重新实验：

| 方法 | Hit@5 | Recall@5 | MRR | 耗时 |
| --- | --- | --- | --- | --- |
| 纯向量 | 1.000 | 1.000 | 1.000 | 787.6 ms |
| 纯 BM25 | 0.800 | 0.800 | 0.722 | 0.3 ms |
| RRF 混合 | 0.933 | 0.933 | 0.856 | 787.9 ms |

**与阶段五对比**：

| 方法 | Hit@5 | Recall@5 | MRR |
| --- | --- | --- | --- |
| 纯向量 | 不变（1.000） | 不变（1.000） | 不变（1.000000） |
| 纯 BM25 | 不变（0.800） | 不变（0.800） | **↓ 0.015394**（0.737616 → 0.722222） |
| RRF 混合 | 不变（0.933） | 不变（0.933） | **↓ 0.001111**（0.856667 → 0.855556） |

**★ 准确表述**：**Hit@5 与 Recall@5 完全不变，但 MRR 存在小幅下降**。
不得把三项指标笼统描述为"完全不变"。

MRR 下降的原因：修复后不再返回无词元交集的文档，原本"零分但排在末尾"
的文档消失，使部分查询中正确文档的**位次**发生变动；MRR 对位次敏感，
Hit@5 只看"是否进入前 5"，故不受影响。

**这是用正确性换取排序指标的微小代价**——原实现的高 MRR
部分来自无关文档参与排序造成的位次虚高。

**原因分析**：修复改变的是 BM25 **返回哪些文档**（从全量降为实际匹配），
但在本语料上，未匹配文档原本就被排在末尾，未进入 Top-5，
因此对 Hit@5 / MRR 无影响。

**修复的实际价值**：

1. **正确性**：函数声明"无匹配返回空列表"与行为终于一致。
2. **防止污染**：当语料扩大、BM25 匹配质量下降时，错误排名才会真正污染 RRF。
   本实验语料规模不足以暴露该风险，但缺陷是真实存在的。
3. **可解释性**：`sources` 中不再出现"BM25 命中了无关文档"的记录。

**★ 本次修复的目标是纠正算法实现错误，不是证明混合检索更优。**
RRF 在本语料上仍不如纯向量，该结论真实保留。

### 10.5 耗时口径区分

| 指标 | 含义 | 实测 |
| --- | --- | --- |
| 向量检索耗时 | 含 query 编码 + 相似度计算 | 787.6 ms |
| BM25 检索耗时 | 分词 + 评分 + 排序 | 0.26 ms |
| **RRF 融合计算（纯）** | 仅融合公式计算 | **0.068 ms** |
| RRF 完整链路 | 三路之和 | 787.9 ms |

**★ RRF 融合本身是微秒级操作**，主要耗时在向量编码。
将"RRF 慢"归因于融合算法是错误的。

### 10.6 自适应加权 RRF（后续候选，本阶段不实现）

队长决策：**保留标准 RRF**，自适应加权作为**后续候选优化方案**。

若后续实施，必须：

1. 在**独立调优集**上确定权重；
2. 在**独立测试集**上验证效果；
3. 不得用同一份数据既调参又评估。

> 复验结果文件：`evaluation/results/stage55-retrieval-after-bm25-fix.json`
> （阶段五原文件 `stage05-retrieval-extended.json` 未被修改）

---

## 11. 相关文档

- [03 数据库设计](./03-database-design.md)（chunks 表、Chroma metadata）
- [05 智能体设计](./05-agent-design.md)（检索工具封装）
- [06 知识脉络设计](./06-knowledge-graph-design.md)（概念抽取与关系）
- [11 测试评估](./11-testing-evaluation.md)（对比实验设计）
