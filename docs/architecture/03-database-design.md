# 03 数据库设计（Database Design）

> 文档状态：设计稿（待人工审核）
> 最后更新：2026-12-19
> 上游：[02 系统架构](./02-system-architecture.md)
> 下游：[04 RAG 设计](./04-rag-design.md)、[07 API 契约](./07-api-contract.md)
> 本文档定义 SQLite 业务库、ChromaDB 向量库、文件存储规则与一致性策略，是数据层唯一权威来源。

---

## 1. 设计原则

| 编号 | 原则 | 说明 |
| --- | --- | --- |
| DB-01 | **ID 使用字符串** | UUID v4（`str`，36 字符），避免自增 ID 在导入导出时冲突 |
| DB-02 | **软删除用于文档** | `documents.deleted_at`，保留引用可追溯性；物理删除由显式清理任务执行 |
| DB-03 | **时间统一 UTC** | 所有 `*_at` 字段存储 UTC ISO 字符串，由 ORM 层处理 |
| DB-04 | **避免过度设计，但预留扩展** | P0 不实现多用户逻辑，但**建 `users` 表并保留 `user_id` 列**（见 §16）；不建 `tags`、`permissions`、`roles` 等无需求表 |
| DB-05 | **引用必须可追溯** | `citations` 冗余存储 `document_id`/`version_id`/`page_no`/`quote`，即使 chunk 被删仍可展示 |
| DB-06 | **JSON 字段用于半结构化** | 元数据、轨迹参数、图谱属性用 `TEXT` 存 JSON，SQLite 不原生支持 JSON 类型但支持 `json_extract` |
| DB-07 | **外键约束开启** | SQLite 需显式 `PRAGMA foreign_keys=ON` |
| DB-08 | **WAL 模式** | 提高并发读性能 |
| DB-09 | **只有 ready 版本参与检索** | `document_versions.status='ready'` 是检索的硬前置条件（见 §9.4） |
| DB-10 | **ID 稳定可重复生成** | `chunk_id`、`vector_id` 由确定性规则生成，重复入库必须得到相同 ID（见 §6.4） |
| DB-11 | **入库幂等** | 同一文件重复入库不产生重复数据（见 §9.5） |

---

## 2. 实体关系总览

### 2.1 实体清单

| # | 表名 | 中文名 | 说明 |
| --- | --- | --- | --- |
| 0 | `users` | 用户 | **P1 启用**；P0 仅一行默认用户（见 §16） |
| 1 | `semesters` | 学期 | 时间维度容器 |
| 2 | `courses` | 课程 | 归属学期 |
| 3 | `documents` | 文档 | 逻辑文档（可多版本） |
| 4 | `document_versions` | 文档版本 | 具体文件快照 |
| 5 | `chunks` | 文本块 | 检索单元（父/子两级） |
| 6 | `concepts` | 知识概念 | 规范化知识点 |
| 7 | `concept_aliases` | 概念别名 | 同义词映射 |
| 8 | `knowledge_relations` | 知识关系 | 概念间关系 |
| 9 | `concept_occurrences` | 概念出现 | 概念 → chunk 的出现位置（支撑"出现于"与证据） |
| 10 | `chat_sessions` | 会话 | 问答会话 |
| 11 | `chat_messages` | 消息 | 会话内消息 |
| 12 | `citations` | 引用 | 回答的证据指针 |
| 13 | `agent_runs` | 智能体执行 | 一次问答的执行记录 |
| 14 | `agent_steps` | 执行步骤 | 节点/工具调用明细 |
| 15 | `processing_tasks` | 处理任务 | 入库任务状态机 |
| 16 | `document_diffs` | 版本差异 | 版本对比结果缓存（P1） |
| 17 | `system_settings` | 系统设置 | 键值配置（非密钥） |
| 18 | `study_sites` | 学习网页缓存 | 资料生成的自足式学习网页、结构化内容与导入包来源（2027-01，见 §3.19） |

**共 19 张表**（阶段六 18 张 + 2027-01 新增 `study_sites`）。

> **合并说明**：候选实体中的"文档处理任务"独立为 `processing_tasks`（与文档解耦，支持重试与审计）；"概念关系"拆为 `knowledge_relations`（概念↔概念）与 `concept_occurrences`（概念↔chunk，作为关系证据来源），避免关系表膨胀。
>
> **`users` 表说明**：本表为**多用户扩展预留**（见 §16）。P0 阶段只插入一行固定默认用户，所有业务表写入该用户的 `user_id`，但查询**不**加 `user_id` 过滤条件。P1 启用登录后，仅需替换 `get_current_user` 实现并加上过滤条件。

**新增预留表 `concept_merge_candidates`（P1）**：用于存放"向量相似但未经确认"的概念合并候选（见 [06 §4.2.1](./06-knowledge-graph-design.md)），避免向量相似度直接触发永久合并。P0 可不建此表（合并候选直接丢弃或记日志），P1 实现概念管理界面时再建。

### 2.2 Mermaid ER 图

```mermaid
erDiagram
    USERS ||--o{ SEMESTERS : owns
    USERS ||--o{ CHAT_SESSIONS : owns
    USERS ||--o{ CONCEPTS : owns

    SEMESTERS ||--o{ COURSES : contains
    COURSES ||--o{ DOCUMENTS : owns
    DOCUMENTS ||--o{ DOCUMENT_VERSIONS : has
    DOCUMENT_VERSIONS ||--o{ CHUNKS : contains
    DOCUMENT_VERSIONS ||--o{ PROCESSING_TASKS : triggers
    DOCUMENT_VERSIONS ||--o{ DOCUMENT_DIFFS : "base_version"
    DOCUMENT_VERSIONS ||--o{ DOCUMENT_DIFFS : "target_version"

    CONCEPTS ||--o{ CONCEPT_ALIASES : has
    CONCEPTS ||--o{ CONCEPT_OCCURRENCES : occurs
    CHUNKS ||--o{ CONCEPT_OCCURRENCES : "found_in"
    CONCEPTS ||--o{ KNOWLEDGE_RELATIONS : "source"
    CONCEPTS ||--o{ KNOWLEDGE_RELATIONS : "target"
    CHUNKS ||--o{ KNOWLEDGE_RELATIONS : "evidence"

    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
    CHAT_MESSAGES ||--o{ CITATIONS : cites
    CHUNKS ||--o{ CITATIONS : "points_to"
    DOCUMENT_VERSIONS ||--o{ CITATIONS : "belongs_to"

    CHAT_MESSAGES ||--o| AGENT_RUNS : triggers
    AGENT_RUNS ||--o{ AGENT_STEPS : records

    USERS {
        string id PK
        string username UK
        string password_hash "P1 only, P0 NULL"
        string display_name
        int is_active
        datetime created_at
        datetime updated_at
        datetime last_login_at
    }

    SEMESTERS {
        string id PK
        string user_id FK "reserved"
        string name UK
        string academic_year
        int term_no
        date start_date
        date end_date
        datetime created_at
        datetime updated_at
    }

    COURSES {
        string id PK
        string user_id FK "reserved"
        string semester_id FK
        string name
        string code
        string teacher
        float credit
        int sort_order
        datetime created_at
        datetime updated_at
    }

    DOCUMENTS {
        string id PK
        string course_id FK
        string title
        string doc_type
        string current_version_id FK
        int version_count
        datetime deleted_at
        datetime created_at
        datetime updated_at
    }

    DOCUMENT_VERSIONS {
        string id PK
        string document_id FK
        int version_no
        string file_name
        string file_path
        string file_ext
        int file_size
        string sha256 UK
        string status
        int page_count
        int chunk_count
        int token_count
        string parser_version
        string error_message
        datetime created_at
        datetime ready_at
    }

    CHUNKS {
        string id PK
        string version_id FK
        string parent_id FK
        int chunk_index
        string chunk_type
        string content
        int char_count
        int page_start
        int page_end
        int para_start
        int para_end
        string section_path
        string content_hash
        datetime created_at
    }

    CONCEPTS {
        string id PK
        string name UK
        string normalized_name
        string category
        string description
        int semester_span
        int document_count
        float importance
        datetime created_at
        datetime updated_at
    }

    CONCEPT_ALIASES {
        string id PK
        string concept_id FK
        string alias
        string alias_normalized
        float similarity
        datetime created_at
    }

    KNOWLEDGE_RELATIONS {
        string id PK
        string source_concept_id FK
        string target_concept_id FK
        string relation_type
        float confidence
        string evidence_chunk_id FK
        string evidence_quote
        string judge_method
        int cross_semester
        datetime created_at
    }

    CONCEPT_OCCURRENCES {
        string id PK
        string concept_id FK
        string chunk_id FK
        string version_id FK
        string semester_id FK
        string course_id FK
        float score
        string extract_method
        datetime created_at
    }

    CHAT_SESSIONS {
        string id PK
        string title
        int message_count
        datetime created_at
        datetime updated_at
    }

    CHAT_MESSAGES {
        string id PK
        string session_id FK
        string role
        string content
        string status
        string agent_run_id FK
        int token_count
        int latency_ms
        datetime created_at
    }

    CITATIONS {
        string id PK
        string message_id FK
        int citation_index
        string chunk_id FK
        string version_id FK
        string document_id FK
        string semester_id FK
        string course_id FK
        string document_title
        int page_no
        string section_path
        string quote
        float score
        boolean is_valid
        datetime created_at
    }

    AGENT_RUNS {
        string id PK
        string session_id FK
        string user_message_id FK
        string assistant_message_id FK
        string intent
        string status
        int tool_call_count
        int retry_count
        int total_tokens
        int total_latency_ms
        string degraded_reason
        datetime created_at
        datetime finished_at
    }

    AGENT_STEPS {
        string id PK
        string run_id FK
        int step_index
        string step_type
        string node_name
        string tool_name
        string input_json
        string output_summary
        string status
        int latency_ms
        int prompt_tokens
        int completion_tokens
        string error_message
        datetime created_at
    }

    PROCESSING_TASKS {
        string id PK
        string version_id FK
        string task_type
        string status
        int progress
        string stage
        int attempt
        string error_code
        string error_message
        datetime created_at
        datetime started_at
        datetime finished_at
    }

    DOCUMENT_DIFFS {
        string id PK
        string document_id FK
        string base_version_id FK
        string target_version_id FK
        string diff_json
        string summary
        int added_count
        int removed_count
        int modified_count
        datetime created_at
    }

    SYSTEM_SETTINGS {
        string key PK
        string value
        datetime updated_at
    }
```

---

## 3. 表结构详细定义

> 通用约定：
> - 所有 `id` 为 `TEXT PRIMARY KEY`，UUID v4 字符串。
> - 所有 `*_at` 为 `TEXT`（ISO 8601 UTC），由 `datetime.utcnow().isoformat() + "Z"` 写入。
> - `boolean` 用 `INTEGER`（0/1）。
> - 未特别说明时 `created_at` 默认 `CURRENT_TIMESTAMP`。

### 3.1 `semesters` — 学期

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id` | **多用户预留**（P0 固定默认用户，查询不加过滤） |
| `name` | TEXT | N | — | UNIQUE(`user_id`,`name`) | 显示名，如"2024-2025学年第一学期" |
| `academic_year` | TEXT | N | — | — | 学年，如"2024-2025" |
| `term_no` | INTEGER | N | — | CHECK(1,2,3) | 学期序号：1 上/2 下/3 短学期 |
| `start_date` | TEXT(date) | Y | NULL | — | 开始日期 `YYYY-MM-DD` |
| `end_date` | TEXT(date) | Y | NULL | — | 结束日期 |
| `note` | TEXT | Y | NULL | — | 备注 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | 创建时间 |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | 更新时间 |

**索引**：
- `ux_semesters_user_name` UNIQUE(`user_id`, `name`)（P0 等价于 `name` 唯一）
- `ix_semesters_user` (`user_id`)
- `ix_semesters_start` (`start_date` DESC)

**业务规则**：
- `end_date >= start_date`（应用层校验）
- 删除学期时若有课程 → 409
- **P0**：`user_id` 固定为默认用户，唯一性等价于 `name` 全局唯一
- **P1**：改为 `(user_id, name)` 唯一，不同用户可用同名学期

---

### 3.2 `courses` — 课程

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留** |
| `semester_id` | TEXT | N | — | FK → `semesters.id` ON DELETE RESTRICT | 所属学期 |
| `name` | TEXT | N | — | — | 课程名，如"数据结构" |
| `code` | TEXT | Y | NULL | — | 课程代码（可选） |
| `teacher` | TEXT | Y | NULL | — | 任课教师 |
| `credit` | REAL | Y | NULL | CHECK(credit > 0) | 学分 |
| `sort_order` | INTEGER | N | 0 | — | 显示顺序 |
| `description` | TEXT | Y | NULL | — | 课程简介 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_courses_sem_name` UNIQUE(`semester_id`, `name`)
- `ix_courses_user` (`user_id`)
- `ix_courses_semester` (`semester_id`, `sort_order`)

**业务规则**：删除课程时若有未删除文档 → 409。

---

### 3.3 `documents` — 文档（逻辑）

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `course_id` | TEXT | N | — | FK → `courses.id` ON DELETE RESTRICT | 所属课程 |
| `title` | TEXT | N | — | — | 文档标题（默认取文件名去扩展名） |
| `doc_type` | TEXT | N | `'other'` | CHECK IN ('slide','note','paper','exercise','other') | 文档类型 |
| `current_version_id` | TEXT | Y | NULL | FK → `document_versions.id` ON DELETE SET NULL | 当前版本（冗余加速） |
| `version_count` | INTEGER | N | 0 | CHECK(>=0) | 版本数（冗余计数） |
| `description` | TEXT | Y | NULL | — | 描述 |
| `deleted_at` | TEXT | Y | NULL | — | 软删除时间，NULL 表示未删除 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ix_documents_course` (`course_id`, `deleted_at`)
- `ix_documents_type` (`doc_type`)
- `ix_documents_deleted` (`deleted_at`)
- `ix_documents_title` (`title`)

**业务规则**：
- 逻辑文档通过 `(course_id, title)` 近似识别"同一份资料的新版本"，**但由用户在 UI 上显式选择"作为新版本上传"**，系统不自动合并，避免误判。
- `deleted_at` 非空时，检索默认过滤掉。

---

### 3.4 `document_versions` — 文档版本

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | — | FK → `users.id` ON DELETE RESTRICT；复合外键成员 | **归属用户（第三轮新增）** |
| `document_id` | TEXT | N | — | 复合 FK → `documents(user_id, id)` ON DELETE CASCADE | 所属逻辑文档 |
| `version_no` | INTEGER | N | — | UNIQUE(`document_id`,`version_no`) | 版本号，从 1 递增 |
| `file_name` | TEXT | N | — | — | 原始文件名 |
| `file_path` | TEXT | N | — | — | 相对路径（见 §7） |
| `file_ext` | TEXT | N | — | CHECK IN ('pdf','docx','md','txt') | 扩展名 |
| `file_size` | INTEGER | N | — | CHECK(>0) | 字节数 |
| `sha256` | TEXT | N | — | UNIQUE(`user_id`,`sha256`) | 文件内容哈希（**用户内**去重依据） |
| `status` | TEXT | N | `'pending'` | CHECK IN ('pending','parsing','chunking','embedding','ready','failed') | 处理状态 |
| `page_count` | INTEGER | Y | NULL | — | PDF 页数 / DOCX 段落估算 |
| `chunk_count` | INTEGER | N | 0 | — | 子块数量 |
| `parent_chunk_count` | INTEGER | N | 0 | — | 父块数量 |
| `char_count` | INTEGER | Y | NULL | — | 清洗后总字符数 |
| `token_count` | INTEGER | Y | NULL | — | 估算 token 数 |
| `parser_version` | TEXT | Y | NULL | — | 解析器版本，如 `pdf-v1` |
| `error_message` | TEXT | Y | NULL | — | 失败原因（脱敏，不含路径） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `ready_at` | TEXT | Y | NULL | — | 就绪时间 |

**索引**：
- `ux_versions_doc_no` UNIQUE(`document_id`, `version_no`)
- `ux_versions_user_sha` UNIQUE(`user_id`, `sha256`)
- `ix_versions_user` (`user_id`)
- `ix_versions_user_sha` (`user_id`, `sha256`)
- `ix_versions_status` (`status`)
- `fk_versions_document_owner` 复合外键 (`user_id`, `document_id`) → `documents(user_id, id)`

**业务规则**：
- `sha256` **用户内唯一** → 同一用户上传相同文件不重复入库；**不同用户**上传相同文件各自建立合法记录。
- 版本归属必须与文档归属一致（由复合外键在数据库层强制，非应用层约定）。
- 状态机：`pending → parsing → chunking → embedding → ready`，任意阶段可 → `failed`。

> **★ 第三轮变更（2026-12-20，队长批准"方案 A"）**
>
> **原设计**：`sha256` 全局唯一，无 `user_id` 列。
>
> **发现的实际问题**：全局唯一使"用户 B 上传与用户 A 相同内容的文件"命中 A 的记录，
> 去重响应把 **A 的 `document_id`、标题、`course_id` 返回给 B**（跨用户信息泄露），
> 同时 B 的资料根本没有入库（功能缺陷）。见 `tests/unit/test_dedup_cross_user.py`。
>
> **新设计**：
> 1. `document_versions` 增加 `user_id`（NOT NULL，无默认值，强制显式传入）；
> 2. 唯一约束改为 `UNIQUE(user_id, sha256)`；
> 3. 去重查询显式限定 `user_id`；
> 4. `documents` 增加 `UNIQUE(user_id, id)`，配合复合外键
>    `(user_id, document_id) → documents(user_id, id)`，
>    在**数据库层**保证版本归属与文档归属一致。
>
> **决策原因**：仅靠应用层过滤无法防住并发与代码遗漏；复合外键是唯一可靠约束。
>
> **兼容性影响**：需要迁移（见 §17）。`DocumentVersion` 的所有创建点必须显式传 `user_id`。
>
> **测试证据**：`tests/unit/test_dedup_cross_user.py`（9 项）、
> `tests/unit/test_migration_round3.py`（迁移专项）。

---

### 3.5 `chunks` — 文本块

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键，格式见 §6.2 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `version_id` | TEXT | N | — | FK → `document_versions.id` ON DELETE CASCADE | 所属版本 |
| `parent_id` | TEXT | Y | NULL | FK → `chunks.id` ON DELETE CASCADE | 父块 ID（父块自身为 NULL） |
| `chunk_index` | INTEGER | N | — | UNIQUE(`version_id`,`chunk_index`) | 版本内顺序号（0 起） |
| `chunk_type` | TEXT | N | `'child'` | CHECK IN ('parent','child') | 父块/子块 |
| `content` | TEXT | N | — | — | 块文本 |
| `char_count` | INTEGER | N | — | — | 字符数 |
| `page_start` | INTEGER | Y | NULL | — | 起始页码（1 起，PDF 有效） |
| `page_end` | INTEGER | Y | NULL | — | 结束页码 |
| `para_start` | INTEGER | Y | NULL | — | 起始段落序号（0 起） |
| `para_end` | INTEGER | Y | NULL | — | 结束段落序号 |
| `section_path` | TEXT | Y | NULL | — | 章节路径，如"第3章 > 3.2 树" |
| `content_hash` | TEXT | N | — | — | 内容哈希（近重复检测） |
| `char_offset_start` | INTEGER | Y | NULL | — | 在清洗后全文中的字符偏移 |
| `char_offset_end` | INTEGER | Y | NULL | — | 结束偏移 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_chunks_version_index` UNIQUE(`version_id`, `chunk_index`)
- `ix_chunks_parent` (`parent_id`)
- `ix_chunks_version_type` (`version_id`, `chunk_type`)
- `ix_chunks_hash` (`content_hash`)

**业务规则**：
- 父块 `chunk_type='parent'`，`parent_id=NULL`，不参与向量检索，仅用于上下文扩展。
- 子块 `chunk_type='child'`，`parent_id` 必填，参与向量与 BM25 检索。

---

### 3.6 `concepts` — 知识概念

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `name` | TEXT | N | — | UNIQUE | 规范名（展示用），如"梯度下降" |
| `normalized_name` | TEXT | N | — | UNIQUE | 规范化键（小写、去空格、去标点） |
| `category` | TEXT | Y | NULL | — | 分类：`algorithm`/`concept`/`theorem`/`tool`/`other` |
| `description` | TEXT | Y | NULL | — | 概念简述（由 LLM 生成，标注来源） |
| `semester_span` | INTEGER | N | 0 | — | 出现的不同学期数（冗余统计） |
| `document_count` | INTEGER | N | 0 | — | 出现的文档数（冗余统计） |
| `occurrence_count` | INTEGER | N | 0 | — | 出现次数（冗余统计） |
| `importance` | REAL | N | 0.0 | CHECK(0<=x<=1) | 重要性（出现频次 + 度数归一化） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_concepts_normalized` UNIQUE(`normalized_name`)
- `ix_concepts_name` (`name`)
- `ix_concepts_importance` (`importance` DESC)

---

### 3.7 `concept_aliases` — 概念别名

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `concept_id` | TEXT | N | — | FK → `concepts.id` ON DELETE CASCADE | 所属概念 |
| `alias` | TEXT | N | — | — | 别名原文，如"Gradient Descent" |
| `alias_normalized` | TEXT | N | — | UNIQUE | 别名规范化键 |
| `similarity` | REAL | Y | NULL | — | 与规范名的相似度（合并时记录） |
| `merge_method` | TEXT | Y | NULL | — | `exact`/`fuzzy`/`embedding`/`manual` |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_alias_normalized` UNIQUE(`alias_normalized`)
- `ix_alias_concept` (`concept_id`)

**说明**：`alias_normalized` 全局唯一，保证一个别名只映射到一个概念，避免歧义。

---

### 3.8 `knowledge_relations` — 知识关系

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `source_concept_id` | TEXT | N | — | FK → `concepts.id` ON DELETE CASCADE | 源概念 |
| `target_concept_id` | TEXT | N | — | FK → `concepts.id` ON DELETE CASCADE | 目标概念 |
| `relation_type` | TEXT | N | — | CHECK IN ('related_to','prerequisite_of','applied_in','evolves_to','part_of') | 关系类型 |
| `confidence` | REAL | N | — | CHECK(0<=x<=1) | 置信度 |
| `evidence_chunk_id` | TEXT | Y | NULL | FK → `chunks.id` ON DELETE SET NULL | 支撑证据块（`prerequisite_of` 必填） |
| `evidence_quote` | TEXT | Y | NULL | — | 证据原文摘录（≤ 300 字符） |
| `judge_method` | TEXT | N | — | CHECK IN ('cooccurrence','embedding','llm','rule','manual') | 判定方法 |
| `cross_semester` | INTEGER | N | 0 | CHECK(0,1) | 是否跨学期（1 是） |
| `cross_course` | INTEGER | N | 0 | CHECK(0,1) | 是否跨课程 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_relations_triple` UNIQUE(`source_concept_id`, `target_concept_id`, `relation_type`)
- `ix_relations_source` (`source_concept_id`, `relation_type`)
- `ix_relations_target` (`target_concept_id`, `relation_type`)
- `ix_relations_cross` (`cross_semester`, `relation_type`)

**业务规则（关键）**：
- `prerequisite_of` 的 `evidence_chunk_id` **不得为 NULL**（应用层强制），`judge_method` 必须为 `llm` 或 `manual`。
- `related_to` 允许 `judge_method='cooccurrence'` 或 `'embedding'`，`evidence_chunk_id` 可为 NULL 但建议填共现块。
- 同一三元组只保留 `confidence` 最高的一条（upsert）。

**★ 本表只存概念间关系（5 种）**：

| 关系类型 | 是否在本表 | 说明 |
| --- | --- | --- |
| `related_to` | ✅ 本表 | 概念 ↔ 概念 |
| `prerequisite_of` | ✅ 本表 | 概念 → 概念，**必须有证据** |
| `applied_in` | ✅ 本表 | 概念 → 概念（P1） |
| `evolves_to` | ✅ 本表 | 概念 → 概念（跨版本演化） |
| `part_of` | ✅ 本表 | 概念 → 概念（整体-部分） |
| `belongs_to_semester` | ❌ **不在本表** | 由 `courses.semester_id` 外键表达 |
| `belongs_to_course` | ❌ **不在本表** | 由 `documents.course_id` 外键表达 |
| `appears_in` | ❌ **不在本表** | 由 `concept_occurrences` 表表达（见 §3.9） |

> **设计理由**：8 种关系类型在 [06 §2.2](./06-knowledge-graph-design.md#22-关系类型) 中统一定义，但**存储位置分三类**：
> ① 概念间语义关系 → `knowledge_relations`（本表）；
> ② 层级归属关系 → 外键（`semester_id` / `course_id`）；
> ③ 出现关系 → `concept_occurrences`。
>
> API 与图谱返回时**统一呈现 8 种**，由查询层组装；数据库中不重复存储结构关系，避免一致性问题。

---

### 3.9 `concept_occurrences` — 概念出现记录

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `concept_id` | TEXT | N | — | FK → `concepts.id` ON DELETE CASCADE | 概念 |
| `chunk_id` | TEXT | N | — | FK → `chunks.id` ON DELETE CASCADE | 出现的块 |
| `version_id` | TEXT | N | — | FK → `document_versions.id` ON DELETE CASCADE | 版本（冗余） |
| `semester_id` | TEXT | N | — | FK → `semesters.id` ON DELETE CASCADE | 学期（冗余，加速跨学期查询） |
| `course_id` | TEXT | N | — | FK → `courses.id` ON DELETE CASCADE | 课程（冗余） |
| `occurrence_weight` | REAL | N | 1.0 | — | 出现权重（标题命中 > 正文）；**与检索分数无关** |
| `extract_method` | TEXT | N | `'llm'` | CHECK IN ('llm','keyword','manual') | 抽取方式 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_occurrence` UNIQUE(`concept_id`, `chunk_id`)
- `ix_occ_concept_sem` (`concept_id`, `semester_id`)
- `ix_occ_chunk` (`chunk_id`)
- `ix_occ_semester` (`semester_id`)

**说明**：该表是"概念 → 学期/课程/文档/页码"追溯的物理基础，也是 `trace_knowledge` 工具的主查询表。

---

### 3.10 `chat_sessions` — 会话

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `title` | TEXT | N | `'新会话'` | — | 会话标题（首问前 20 字） |
| `message_count` | INTEGER | N | 0 | — | 消息数（冗余） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | 最后活跃时间 |

**索引**：`ix_sessions_updated` (`updated_at` DESC)

---

### 3.11 `chat_messages` — 消息

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `session_id` | TEXT | N | — | FK → `chat_sessions.id` ON DELETE CASCADE | 所属会话 |
| `role` | TEXT | N | — | CHECK IN ('user','assistant','system') | 角色 |
| `content` | TEXT | N | — | — | 消息文本 |
| `status` | TEXT | N | `'completed'` | CHECK IN ('streaming','completed','failed','degraded') | 状态 |
| `agent_run_id` | TEXT | Y | NULL | FK → `agent_runs.id` ON DELETE SET NULL | 关联执行记录 |
| `token_count` | INTEGER | Y | NULL | — | token 数 |
| `latency_ms` | INTEGER | Y | NULL | — | 生成耗时 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ix_messages_session` (`session_id`, `created_at`)
- `ix_messages_run` (`agent_run_id`)

---

### 3.12 `citations` — 引用

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键，格式 `cit_<ulid>` |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `message_id` | TEXT | N | — | FK → `chat_messages.id` ON DELETE CASCADE | 所属回答消息 |
| `citation_index` | INTEGER | N | — | UNIQUE(`message_id`,`citation_index`) | 引用编号（1 起），对应答案中的 `[n]` |
| `chunk_id` | TEXT | Y | NULL | FK → `chunks.id` ON DELETE SET NULL | 来源块 |
| `version_id` | TEXT | Y | NULL | FK → `document_versions.id` ON DELETE **SET NULL** | 来源版本（第三轮由 CASCADE 改） |
| `document_id` | TEXT | Y | NULL | FK → `documents.id` ON DELETE **SET NULL** | 来源文档（第三轮由 CASCADE 改） |
| `semester_id` | TEXT | Y | NULL | FK → `semesters.id` ON DELETE **SET NULL** | 学期（第三轮由 CASCADE 改） |
| `course_id` | TEXT | Y | NULL | FK → `courses.id` ON DELETE **SET NULL** | 课程（第三轮由 CASCADE 改） |
| `document_title` | TEXT | N | — | — | 文档标题快照 |
| `semester_name` | TEXT | Y | NULL | — | 学期名快照 |
| `course_name` | TEXT | Y | NULL | — | 课程名快照 |
| `version_no` | INTEGER | Y | NULL | — | 版本号快照（第三轮新增） |
| `page_no` | INTEGER | Y | NULL | — | 页码（PDF 有效） |
| `section_path` | TEXT | Y | NULL | — | 章节路径 |
| `quote` | TEXT | N | — | — | 引用原文（≤ 500 字符，用于高亮与校验） |
| `char_offset_start` | INTEGER | Y | NULL | — | 块内起始偏移 |
| `char_offset_end` | INTEGER | Y | NULL | — | 块内结束偏移 |
| `relevance` | TEXT | Y | NULL | CHECK IN ('high','medium','low') | 相关度定性分档（**不是** RRF 分数，不展示百分比） |
| `is_valid` | INTEGER | N | 1 | CHECK(0,1) | 证据是否仍有效 |
| `source_available` | INTEGER | N | 1 | CHECK(0,1) | 引用创建时来源是否可访问（第三轮新增） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_citations_msg_idx` UNIQUE(`message_id`, `citation_index`)
- `ix_citations_message` (`message_id`)
- `ix_citations_document` (`document_id`)
- `ix_citations_version` (`version_id`)
- `ix_citations_user` (`user_id`)

**设计要点**：
- **快照冗余**：`document_title`/`semester_name`/`course_name`/`quote` 均冗余存储，即使原文被删，引用仍可展示（标记 `is_valid=0`）。
- `citation_index` 与答案文本中的 `[n]` 严格一一对应，由后端生成，模型无权指定。

> **★ 第三轮变更（2026-12-20，队长批准"决策二"）**
>
> **原设计**：`version_id`/`document_id`/`semester_id`/`course_id` 为 NOT NULL + `ON DELETE CASCADE`。
>
> **发现的实际问题**：与 §8.3「文档物理删除 → citations 保留（快照）」和
> §9.8「禁止因文档删除而让历史引用变成空白」**直接冲突**——
> 硬删除资料时，数据库会级联**静默删除**引用行，历史回答的 `[n]` 全部失去依据。
> 实测确认：原实现的 `delete_document(hard=True)` 显式执行
> `DELETE FROM citations WHERE document_id = ?`，与设计相反。
>
> **新设计**：
> 1. 四个来源外键改为**可空 + `ON DELETE SET NULL`**，删除来源只置空指针；
> 2. 补齐设计 §9.8 要求但原实现缺失的 `version_no` 快照字段；
> 3. 新增 `source_available`，记录"引用创建时来源是否可访问"，
>    避免事后把不可用来源伪造成可用状态。
>
> **为什么 `message_id` 仍为 CASCADE**：引用依附于回答消息。删除整个会话是用户
> 主动放弃该段历史，回答与引用应一起删除。这与"删除**资料**不删引用"是两个场景，
> §8.3 的删除影响矩阵也只在"文档/版本"维度要求保留引用。
>
> **兼容性影响**：需要迁移（见 §17）。`Citation` 的读取方必须处理
> `document_id`/`version_id` 为 NULL 的情况（用快照字段展示）。
>
> **测试证据**：`tests/unit/test_citation_history.py`、`tests/unit/test_migration_round3.py`。

---

### 3.13 `agent_runs` — 智能体执行记录

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键，格式 `run_<ulid>` |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `session_id` | TEXT | N | — | FK → `chat_sessions.id` ON DELETE CASCADE | 会话 |
| `user_message_id` | TEXT | Y | NULL | FK → `chat_messages.id` ON DELETE SET NULL | 触发消息 |
| `assistant_message_id` | TEXT | Y | NULL | FK → `chat_messages.id` ON DELETE SET NULL | 产出消息 |
| `intent` | TEXT | Y | NULL | — | 识别出的意图：`search`/`trace`/`compare`/`locate`/`apply`/`chat` |
| `plan_json` | TEXT | Y | NULL | — | 规划结果 JSON |
| `status` | TEXT | N | `'running'` | CHECK IN ('running','succeeded','failed','degraded') | 状态 |
| `tool_call_count` | INTEGER | N | 0 | — | 工具调用次数 |
| `retry_count` | INTEGER | N | 0 | — | 证据不足重试次数 |
| `llm_call_count` | INTEGER | N | 0 | — | LLM 调用次数 |
| `total_tokens` | INTEGER | N | 0 | — | 总 token |
| `total_latency_ms` | INTEGER | Y | NULL | — | 总耗时 |
| `degraded_reason` | TEXT | Y | NULL | — | 降级原因：`llm_timeout`/`llm_unavailable`/`no_api_key`/`budget_exceeded` |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `finished_at` | TEXT | Y | NULL | — | — |

**索引**：
- `ix_runs_session` (`session_id`, `created_at`)
- `ix_runs_status` (`status`)

---

### 3.14 `agent_steps` — 执行步骤

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `run_id` | TEXT | N | — | FK → `agent_runs.id` ON DELETE CASCADE | 所属执行 |
| `step_index` | INTEGER | N | — | UNIQUE(`run_id`,`step_index`) | 步骤序号（0 起） |
| `step_type` | TEXT | N | — | CHECK IN ('node','tool','llm','retrieval') | 步骤类型 |
| `node_name` | TEXT | Y | NULL | — | LangGraph 节点名 |
| `tool_name` | TEXT | Y | NULL | — | 工具名 |
| `input_json` | TEXT | Y | NULL | — | 输入参数（脱敏） |
| `output_summary` | TEXT | Y | NULL | — | 输出摘要（不含全文） |
| `status` | TEXT | N | `'running'` | CHECK IN ('running','succeeded','failed','skipped') | 状态 |
| `latency_ms` | INTEGER | Y | NULL | — | 耗时 |
| `prompt_tokens` | INTEGER | Y | NULL | — | — |
| `completion_tokens` | INTEGER | Y | NULL | — | — |
| `error_message` | TEXT | Y | NULL | — | 错误（脱敏） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：
- `ux_steps_run_index` UNIQUE(`run_id`, `step_index`)
- `ix_steps_run` (`run_id`, `step_index`)
- `ix_steps_tool` (`tool_name`)

**说明**：前端"执行轨迹"面板的数据源。`output_summary` 仅存摘要（如"召回 8 条片段"），**不存模型隐藏推理**。

---

### 3.15 `processing_tasks` — 文档处理任务

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键，格式 `task_<ulid>` |
| `user_id` | TEXT | N | `DEFAULT_USER_ID` | FK → `users.id`（冗余） | **多用户预留**（P0 固定默认用户） |
| `version_id` | TEXT | N | — | FK → `document_versions.id` ON DELETE CASCADE | 目标版本 |
| `task_type` | TEXT | N | `'ingest'` | CHECK IN ('ingest','reindex','concept_extract','graph_build') | 任务类型 |
| `status` | TEXT | N | `'queued'` | CHECK IN ('queued','running','succeeded','failed','canceled') | 状态 |
| `stage` | TEXT | Y | NULL | — | 当前阶段：`parse`/`clean`/`chunk`/`embed`/`persist` |
| `progress` | INTEGER | N | 0 | CHECK(0<=x<=100) | 进度百分比 |
| `attempt` | INTEGER | N | 1 | — | 尝试次数 |
| `error_code` | TEXT | Y | NULL | — | 错误码，如 `PARSE_ENCRYPTED` |
| `error_message` | TEXT | Y | NULL | — | 错误描述（脱敏） |
| `meta_json` | TEXT | Y | NULL | — | 附加信息（chunk 数、耗时等） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `started_at` | TEXT | Y | NULL | — | — |
| `finished_at` | TEXT | Y | NULL | — | — |

**索引**：
- `ix_tasks_version` (`version_id`, `created_at` DESC)
- `ix_tasks_status` (`status`)

---

### 3.16 `document_diffs` — 版本差异缓存（P1）

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键 |
| `document_id` | TEXT | N | — | FK → `documents.id` ON DELETE CASCADE | 文档 |
| `base_version_id` | TEXT | N | — | FK → `document_versions.id` ON DELETE CASCADE | 基线版本 |
| `target_version_id` | TEXT | N | — | FK → `document_versions.id` ON DELETE CASCADE | 目标版本 |
| `diff_json` | TEXT | N | — | — | 差异结构 JSON |
| `summary` | TEXT | Y | NULL | — | 变更摘要（LLM 或统计） |
| `summary_method` | TEXT | Y | NULL | — | `llm`/`statistics` |
| `added_count` | INTEGER | N | 0 | — | 新增段落数 |
| `removed_count` | INTEGER | N | 0 | — | 删除段落数 |
| `modified_count` | INTEGER | N | 0 | — | 修改段落数 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**索引**：`ux_diff_pair` UNIQUE(`base_version_id`, `target_version_id`)

---

### 3.17 `system_settings` — 系统设置

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `key` | TEXT | N | — | PK | 配置键 |
| `value` | TEXT | Y | NULL | — | 配置值（JSON 或字符串） |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |

**禁止存储**：API Key、密码、任何凭据。仅存 UI 偏好（如默认页面、图谱布局）。

---

### 3.18 `users` — 用户（★ 多用户扩展预留）

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | 主键，UUID v4 |
| `username` | TEXT | N | — | UNIQUE, CHECK(len 3~32) | 登录名；P0 固定 `local` |
| `password_hash` | TEXT | Y | NULL | — | Argon2id 哈希；**P0 为 NULL** |
| `display_name` | TEXT | Y | NULL | — | 显示名 |
| `is_active` | INTEGER | N | 1 | CHECK IN (0,1) | 是否启用 |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | — |
| `last_login_at` | TEXT | Y | NULL | — | 最后登录时间；P0 为 NULL |

**索引**：
- `ux_users_username` UNIQUE(`username`)

**P0 数据**：仅一行

| 字段 | 值 |
| --- | --- |
| `id` | `00000000-0000-4000-8000-000000000001` |
| `username` | `local` |
| `password_hash` | `NULL` |
| `display_name` | `本地用户` |

**业务规则**：
- P0：不做任何鉴权，`get_current_user()` 永远返回该用户
- P1：登录校验 `username` + Argon2id 验证 `password_hash`
- **禁止**在 `password_hash` 中存明文；**禁止**把该字段暴露给任何 API

> 完整多用户设计与迁移路径见 §16。

---

### 3.19 `study_sites` — 学习网页与生成缓存

> 2027-01 新增（资料 → 自足式学习网页）。同一用户、同一原文件 SHA-256 与流水线版本只保留一份生成结果；
> 缓存键 `cache_key = sha256(source_sha256 + "|" + pipeline_version)`。导入完整学习包只写入本表与一条
> “导入学习网页”占位 `documents` 记录（`version_count=0`、`current_version_id=NULL`），**不创建**
> `document_versions`/`chunks`，因此不会进入检索、问答与图谱。

| 字段 | 类型 | 空 | 默认 | 键/约束 | 用途 |
| --- | --- | --- | --- | --- | --- |
| `id` | TEXT | N | — | PK | UUID v4 |
| `user_id` | TEXT | N | — | FK users.id RESTRICT | 归属用户（所有查询必须过滤） |
| `document_id` | TEXT | N | — | FK documents.id CASCADE, UNIQUE | 关联的资料记录；导入包对应占位资料 |
| `source_sha256` | TEXT | N | — | UNIQUE(user_id, source_sha256, pipeline_version) | 原文件内容 SHA-256 |
| `pipeline_version` | TEXT | N | — | 同上 | 生成流程/提示词/模板版本，如 `study-site-v1` |
| `cache_key` | TEXT | N | — | INDEX | 源哈希 + 流水线版本的缓存键 |
| `title` | TEXT | N | — | — | 学习网页标题（≤200） |
| `origin` | TEXT | N | `generated` | CHECK generated/imported | 来源：本机生成或学习包导入 |
| `source_type` | TEXT | N | `document` | CHECK document/video | 预留视频；本期只支持 document |
| `site_json` | TEXT | N | — | — | 结构化 `site.json`（讲解块、题目、解答、锚点；不含密钥） |
| `assets_json` | TEXT | N | `[]` | — | 已验证的本地图片资源（路径/媒体类型/SHA-256/base64） |
| `created_at` | TEXT | N | CURRENT_TIMESTAMP | — | 创建时间 |
| `updated_at` | TEXT | N | CURRENT_TIMESTAMP | — | 更新时间（原文件或版本变化时整页重生成并更新） |

**索引**：`ux_study_sites_source_version` UNIQUE(`user_id`, `source_sha256`, `pipeline_version`)；
`ux_study_sites_document` UNIQUE(`document_id`)；`ix_study_sites_user`；`ix_study_sites_cache`。

**一致性**：
- 生成失败（上游错误、预算不足、结构/覆盖校验失败）不写入或更新本表，不产生半成品页面。
- 导入时先完整校验 manifest/schema/哈希/路径/大小，再在同一事务中创建占位资料与学习网页；
  已存在相同 `user_id + source_sha256 + pipeline_version` 时幂等返回，不重复创建。
- 删除资料按其生命周期处理：软删除后学习网页随资料隐藏，硬删除时本表行级联删除。
- 原文件或流水线版本变化后再次生成会重新调用模型并更新本行；同一缓存键默认 0 次模型调用。

---

## 4. SQLite 初始化配置

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;
PRAGMA cache_size = -20000;  -- 约 20 MB
```

**SQLAlchemy 2.0 声明式模型约定**：

| 项 | 约定 |
| --- | --- |
| 基类 | `class Base(DeclarativeBase)` |
| 主键 | `id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)` |
| 时间 | `created_at: Mapped[str] = mapped_column(String(32), default=utc_now_iso)` |
| 关系 | 显式 `lazy="selectin"` 或 `lazy="raise"`（禁止隐式 N+1） |
| 索引 | 通过 `__table_args__` 声明 |
| 迁移 | 阶段三决定用 Alembic 或 `create_all` + 手写脚本 |

---

## 5. ChromaDB 向量库设计

### 5.1 Collection 定义

| 项 | 值 |
| --- | --- |
| Collection 名 | `xuemai_chunks_v1` |
| 用途 | 存储**子块**向量（父块不入库） |
| 距离度量 | `cosine`（余弦距离） |
| 相似度换算 | `similarity = 1 - distance` |
| 向量维度 | **1024（待实测确认，以 Qwen3-Embedding-0.6B 实际输出为准）** |
| 持久化 | `PersistentClient(path=CHROMA_PERSIST_DIR)` |
| 创建参数 | `{"hnsw:space": "cosine", "hnsw:construction_ef": 100, "hnsw:M": 16}` |

> **维度说明**：Qwen3-Embedding-0.6B 的向量维度以模型卡与实际加载结果为准。设计阶段按 1024 规划；若实测为其他值（如 896/1536），需在阶段三首次加载后确认并更新本文档与 `EMBEDDING_DIM` 配置。**本设计不做断言，标记为待验证（V-01）**。

### 5.2 Chroma 记录结构

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | str | **等于** `chunks.id`（子块 ID） |
| `embedding` | list[float] | 归一化后的向量（cosine 下建议 L2 归一化） |
| `document` | str | 子块文本内容 |
| `metadata` | dict | 见 §5.3 |

### 5.3 Metadata 字段（Chroma 仅支持标量）

| key | 类型 | 说明 | 是否可过滤 |
| --- | --- | --- | --- |
| `chunk_id` | str | 冗余，便于反查 | ✅ |
| `version_id` | str | 文档版本 | ✅ |
| `document_id` | str | 逻辑文档 | ✅ |
| `semester_id` | str | 学期 | ✅ |
| `course_id` | str | 课程 | ✅ |
| `chunk_type` | str | 固定 `"child"` | ✅ |
| `chunk_index` | int | 版本内序号 | ✅ |
| `parent_id` | str | 父块 ID | ✅ |
| `page_start` | int | 起始页（-1 表示无） | ✅ |
| `page_end` | int | 结束页 | ✅ |
| `para_start` | int | 起始段（-1 表示无） | ✅ |
| `doc_type` | str | 文档类型 | ✅ |
| `semester_name` | str | 学期名（便于展示，冗余） | ✅ |
| `course_name` | str | 课程名（冗余） | ✅ |
| `document_title` | str | 文档标题（冗余） | ✅ |
| `version_no` | int | 版本号 | ✅ |
| `char_count` | int | 字符数 | ✅ |
| `content_hash` | str | 内容哈希（去重用） | ✅ |

**Chroma metadata 限制**：
- 值只能是 `str`/`int`/`float`/`bool`，不能是 `None`、`list`、`dict`。
- 无页码时用 `-1` 而非 `None`。
- 元数据总大小建议 < 4 KB/条。

### 5.4 检索调用示例（设计示意）

```python
results = collection.query(
    query_embeddings=[query_vec],
    n_results=20,
    where={
        "$and": [
            {"semester_id": {"$eq": semester_id}},
            {"chunk_type": {"$eq": "child"}},
        ]
    },
    include=["documents", "metadatas", "distances"],
)
```

> 若 `semester_id` 为空则不加该条件；多个课程用 `{"course_id": {"$in": [...]}}`。

---

## 6. 文本块唯一标识与关联规则

### 6.1 ID 生成策略

| 实体 | 格式 | 示例 |
| --- | --- | --- |
| 学期 | UUID v4 | `3f2a...` |
| 课程 | UUID v4 | `7b1c...` |
| 文档 | UUID v4 | `a9d2...` |
| 版本 | UUID v4 | `c4e8...` |
| Chunk | `{version_id[:8]}_{chunk_index:05d}_{type}` | `c4e8a1b2_00042_child` |
| 概念 | `cpt_` + UUID 前 16 位 | `cpt_9f3a2b1c4d5e6f70` |
| 引用 | `cit_` + ULID | `cit_01HQ...` |
| 执行 | `run_` + ULID | `run_01HQ...` |
| 任务 | `task_` + ULID | `task_01HQ...` |

### 6.2 Chunk ID 设计理由

- **确定性**：`version_id + chunk_index + type` 唯一确定一个块，重跑切分时若参数不变则 ID 不变 → 幂等。
- **可读性**：调试时一眼看出属于哪个版本的第几块。
- **与 Chroma 对齐**：Chroma 的 `id` 直接用 `chunks.id`，无需额外映射表。

> **注意**：若切分参数变更（`CHUNK_SIZE` 改变），`chunk_index` 语义变化，需通过 `reindex` 生成新版本或整体重建。设计上**参数变更视为需要重建索引**，在 `parser_version`/`chunker_version` 中记录。

### 6.4 确定性 ID 生成规则（★ 硬约束：可重复生成）

`chunk_id` 与 `vector_id` 必须是**纯函数**，只依赖内容与位置，不依赖时间、随机数、进程状态。

```python
def make_chunk_id(version_id: str, chunk_index: int, chunk_type: str) -> str:
    """
    确定性 chunk_id 生成器

    约束：
    - 不包含时间戳
    - 不包含随机数
    - 不包含模型名/模型版本（换模型不应改变 chunk_id）
    - 不包含 chunk 文本内容（避免文本微调导致 ID 全变）
    """
    return f"{version_id[:8]}_{chunk_index:05d}_{chunk_type}"

def make_vector_id(chunk_id: str) -> str:
    """Chroma 向量 ID 与 chunk_id 完全一致，无需额外映射"""
    return chunk_id
```

| 属性 | 要求 | 验证方式 |
| --- | --- | --- |
| 确定性 | 相同 `(version_id, chunk_index, chunk_type)` 永远得到相同 ID | 单测：调用 1000 次结果一致 |
| 唯一性 | 不同三元组不碰撞 | `chunk_index` 在同一 version 内唯一 |
| 长度稳定 | 固定 8 + 1 + 5 + 1 + len(type) | 单测断言 |
| 无外部依赖 | 不读配置、不读时钟、不读随机源 | 代码审查 |

**为什么 `chunk_index` 用 5 位零填充**：4 万 chunk 时最大索引 < 100000，5 位足够；零填充保证字符串排序与数值排序一致，便于调试与分页。

**为什么 `chunk_id` 不含模型信息**：更换 Embedding 模型时只重算向量，`chunk_id` 不变，历史引用继续有效（见 §9.9）。

### 6.3 SQLite ↔ ChromaDB 关联

```
chunks.id  ==  chroma.id
chunks.version_id  ==  chroma.metadata.version_id
chunks.content  ==  chroma.document
```

- **单一真相源**：`chunks` 表是权威数据；Chroma 是可重建的派生索引。
- **重建能力**：删除 Chroma collection 后，可从 SQLite `chunks` 表全量重放向量化（`scripts/rebuild_index.py`，阶段三实现）。
- **校验**：`GET /api/v1/system/health` 比对 `SELECT COUNT(*) FROM chunks WHERE chunk_type='child'` 与 `collection.count()`，不一致则告警。

---

## 7. 原始文件存储路径规则

### 7.1 目录结构

```
storage/
├── documents/                     # 原始文件（内容寻址）
│   ├── ab/
│   │   └── abcdef1234567890...pdf
│   └── cd/
│       └── cdef5678...docx
├── models/                        # 本地模型权重（gitignore）
│   └── Qwen3-Embedding-0.6B/
├── temp/                          # 上传临时文件（定期清理）
└── exports/                       # 导出（P2）
```

### 7.2 路径生成规则

| 项 | 规则 |
| --- | --- |
| 文件名 | `{sha256}.{ext}`（内容寻址，天然去重） |
| 子目录 | `sha256[:2]`（两级散列，避免单目录文件过多） |
| 存储路径 | `storage/documents/{sha256[:2]}/{sha256}.{ext}` |
| DB 存储值 | **相对路径** `documents/ab/abcdef....pdf`（相对 `DOCUMENT_STORAGE_DIR` 的父目录） |
| 绝对路径 | 运行时由 `Path(STORAGE_ROOT) / relative_path` 拼接 |

**设计理由**：
- 内容寻址 → 同一文件天然只存一份。
- 哈希命名 → 避免文件名注入、路径穿越、中文编码问题。
- 相对路径 → 便于整体迁移（换机器只需改根目录）。
- **原始文件名保留在 `document_versions.file_name`**，展示与下载时使用。

### 7.3 安全约束

| 约束 | 说明 |
| --- | --- |
| 路径穿越防护 | 上传文件名仅用于展示，实际存储用哈希；禁止使用用户文件名拼路径 |
| 扩展名白名单 | `pdf`/`docx`/`md`/`txt` |
| MIME 校验 | 结合 `python-magic` 或扩展名 + 魔数首字节校验（PDF `%PDF`、DOCX `PK\x03\x04`） |
| 大小限制 | `MAX_UPLOAD_MB`（默认 50） |
| 临时文件 | 流式写入 `storage/temp/{uuid}`，校验通过后 `os.replace` 原子移动到最终路径 |

---

## 8. 文档删除与重新索引机制

### 8.1 删除流程（软删除 + 物理清理两阶段）

```mermaid
flowchart TD
    A["DELETE /api/v1/documents/{id}"] --> B["软删除: documents.deleted_at = now"]
    B --> C["更新关联 citations.is_valid = 0"]
    C --> D["从检索中排除: 查询加 deleted_at IS NULL"]
    D --> E["返回 204"]
    E --> F["后台清理任务（可选触发）"]
    F --> G["删除 Chroma 中 version 的所有向量<br/>collection.delete(where={'version_id': ...})"]
    G --> H{"物理删除文件?"}
    H -- 是 --> I["检查 sha256 是否被其他 version 引用"]
    I --> J{"被引用?"}
    J -- 是 --> K["保留文件"]
    J -- 否 --> L["删除 storage/documents/... 文件"]
    H -- 否 --> M["保留文件（保守策略）"]
    K --> N["删除 chunks / occurrences"]
    L --> N
    M --> N
    N --> O["标记 version.status = 'deleted'"]
```

**为什么两阶段**：
- 软删除保证引用可追溯（用户可能还在看历史会话）。
- 物理清理独立执行，失败不影响用户操作。
- 本阶段设计保守策略：**默认只软删除 + 删除向量，不删原始文件**，由 `scripts/cleanup_orphans.py` 手动执行。

### 8.2 重新索引流程

| 触发 | 场景 | 行为 |
| --- | --- | --- |
| 用户手动重试 | 入库失败 | `POST /api/v1/documents/{id}/reindex`，同一 version 重跑 |
| 切分参数变更 | 开发者调整 `CHUNK_SIZE` | 全量重建（脚本），版本号不变但 `chunker_version` 更新 |
| 模型更换 | Embedding 模型替换 | 全量重建向量（新 collection `xuemai_chunks_v2`） |
| 一致性修复 | 检测到 SQLite/Chroma 不一致 | 按 version 粒度重建 |

**重跑幂等保证**：
1. 删除该 `version_id` 下的全部 `chunks`（级联删 occurrences）与 Chroma 向量。
2. 重新解析、切分、向量化。
3. 若中途失败，`version.status='failed'`，DB 中无残留（事务 + 补偿）。

### 8.3 删除影响矩阵

| 删除对象 | chunks | Chroma | citations | occurrences | relations |
| --- | --- | --- | --- | --- | --- |
| 文档（软删） | 保留 | 删除 | `is_valid=0` | 保留 | 保留 |
| 文档（物理） | 删除 | 删除 | **保留（快照）**，指针 `SET NULL` | 删除 | `evidence_chunk_id` 置 NULL |
| 版本 | 删除 | 删除 | `is_valid=0`，指针 `SET NULL` | 删除 | 同上 |
| 课程 | 禁止（有文档时 409） | — | — | — | — |
| 学期 | 禁止（有课程时 409） | — | — | — | — |

**★ 第三轮实现核对（2026-12-20）**：

上表「文档（物理）→ citations 保留（快照）」在原实现中**未被遵守**：
`delete_document(hard=True)` 会执行 `DELETE FROM citations WHERE document_id = ?`，
把历史引用一并删除。现已修正为：

1. 硬删除**不删除** `citations` 行，只把 `is_valid` 置 0（在软删除阶段完成）；
2. 来源指针由外键 `ON DELETE SET NULL` 自动置空；
3. 展示侧依靠 `document_title` / `course_name` / `semester_name` / `version_no`
   / `page_no` / `section_path` / `quote` 等快照字段继续渲染，
   并依据 `source_available` 与指针是否为 NULL 标注"来源已不可用"；
4. 已删除来源的原始文件**不再可下载**（普通下载接口对已删资料返回 404），
   文本块已删除故不可检索。

**物理文件删除的前置检查**（原实现缺失，已补）：

硬删除前必须确认该 `file_path` 没有**其他仍存在的版本**引用。
内容寻址（`{sha256}.{ext}`）意味着不同用户可能有相同 `sha256`；
无条件删除会误删他人仍在使用的文件。实测确认该缺陷已修复
（`tests/unit/test_file_lifecycle.py`）。

---

## 9. 入库失败后的数据一致性处理

### 9.1 一致性风险点

| 阶段 | 风险 | 后果 |
| --- | --- | --- |
| 文件已存、DB 未写 | 进程崩溃 | 孤儿文件（无害，可清理） |
| DB chunk 已写、Chroma 未写 | 向量化中断 | 检索缺失该文档 |
| Chroma 已写、DB 未提交 | 事务失败 | 孤儿向量（脏数据） |
| 部分 batch 成功 | 批处理中断 | 半成品 |

### 9.2 一致性策略

| 策略 | 实现 |
| --- | --- |
| **顺序**：先 DB 后 Chroma | DB 提交成功后再写 Chroma，DB 是权威源 |
| **补偿删除** | Chroma 写入失败 → 删除本次已写入的 Chroma 向量 + 回滚 DB 事务 |
| **状态机驱动** | `version.status` 明确标记进度，异常时置 `failed` |
| **幂等重试** | 重试前先按 `version_id` 清理残留（DB + Chroma） |
| **对账任务** | `scripts/check_consistency.py`（阶段三）：比对 chunk 数与 Chroma 数，输出差异报告 |
| **孤儿清理** | 定期清理 `storage/temp/` 与无 DB 引用的文件 |

### 9.3 入库事务边界

```
[事务1] 创建 document + version (status=pending) + task (queued)  → commit
[阶段A] 解析 + 清洗 + 切分（纯内存，无 DB 写入）
[事务2] 批量写入 chunks (status=chunking)  → commit
[阶段B] 向量化（GPU/CPU，无 DB 写入）
[事务3] 写 Chroma（非事务）→ 成功
[事务4] 更新 version.status=ready, counts；task.status=succeeded  → commit
若阶段B/事务3失败 → [补偿] 删除 Chroma 向量 + [事务5] 删除 chunks + status=failed
```

**关键约束**：`chunks` 先入库再向量化，保证"即使向量化失败，也能从 SQLite 重建索引"。

### 9.4 只有 ready 版本参与检索（★ 硬约束）

**规则**：任何检索（向量、BM25、图谱扩展、引用定位）的候选集，必须满足以下**全部**条件：

```sql
-- 检索候选集的唯一合法来源
SELECT v.id
FROM document_versions v
JOIN documents d ON d.id = v.document_id
WHERE v.status = 'ready'          -- ① 版本必须 ready
  AND d.deleted_at IS NULL        -- ② 文档未删除
  AND v.id = d.current_version_id -- ③ 只用当前版本（方案 B）
  AND v.chunk_count > 0           -- ④ 必须有块
```

| 状态 | 是否参与检索 | 说明 |
| --- | --- | --- |
| `pending` / `parsing` / `chunking` / `embedding` | ❌ | 半成品，向量可能不完整 |
| `ready` | ✅ | 唯一允许的状态 |
| `failed` | ❌ | 入库失败 |
| `deleted` | ❌ | 已删除 |
| 文档 `deleted_at IS NOT NULL` | ❌ | 文档级软删除优先于版本状态 |

**实现位置**（三层防御，任一层失效仍安全）：

1. `RetrievalService._get_eligible_version_ids()` 统一产出候选 version 集合。
2. Chroma `where={"version_id": {"$in": eligible_ids}}`。
3. 检索结果后置过滤：丢弃 `version_id ∉ eligible_ids` 的项（兜底）。

> **为什么需要第 3 层**：Chroma 与 SQLite 可能短暂不一致（如删除向量失败），后置过滤保证用户永远不会看到已删除/未就绪内容。

### 9.5 重复入库的幂等性（★ 硬约束）

**触发场景**：

| 场景 | 说明 |
| --- | --- |
| 用户重复上传同一文件 | `sha256` 相同 → 返回已有文档，`duplicate=true` |
| 入库失败后重试 | 同一 `version_id` 重跑 |
| 进程崩溃后重启重跑 | 同上 |
| 手动触发 reindex | 同上 |

**幂等实现规则**：

```
1. 入库开始前：DELETE FROM chunks WHERE version_id = ?    （级联删 occurrences）
                collection.delete(where={"version_id": ?})
2. 用确定性规则重新生成 chunk_id（见 §6.4）→ 重复执行得到相同 ID
3. 写入 chunks（INSERT ... ON CONFLICT(id) DO UPDATE）
4. 写入 Chroma：先 delete 再 add（Chroma 的 upsert 语义不稳定，显式两步）
5. 校验：SELECT COUNT(*) FROM chunks WHERE version_id=? 必须等于 collection.count(where={version_id})
```

**幂等断言**（验收标准）：对同一文件连续入库 3 次，第 2、3 次的 `chunks` 行数与 `chunk_id` 集合必须与第 1 次**完全一致**。

### 9.6 系统重启后的未完成任务恢复（★ 硬约束）

**问题**：进程崩溃或重启时，`processing_tasks` 中可能存在状态为 `queued`/`parsing`/`chunking`/`embedding` 的僵尸任务，对应 `version.status` 停留在中间态。

**启动自检流程**（`app/main.py` 的 `lifespan` 启动钩子）：

```python
async def recover_interrupted_tasks():
    """启动时执行，处理上次异常退出的残留"""
    # 1. 找出所有非终态任务
    stale = SELECT * FROM processing_tasks
            WHERE status IN ('queued','parsing','chunking','embedding')

    for task in stale:
        # 2. 判断是否真的中断（无活跃 worker）
        #    单进程部署：启动时不可能有活跃 worker，全部视为中断
        # 3. 清理该 version 的残留数据
        DELETE FROM chunks WHERE version_id = task.version_id
        collection.delete(where={"version_id": task.version_id})
        # 4. 标记为可重试
        UPDATE processing_tasks SET status='failed',
               error_message='interrupted_by_restart', finished_at=now
               WHERE id = task.id
        UPDATE document_versions SET status='failed',
               error_message='interrupted_by_restart'
               WHERE id = task.version_id

    # 5. 可选：自动重试（默认关闭，避免启动即打满 GPU）
    if settings.AUTO_RETRY_ON_STARTUP:
        for task in stale: enqueue(task.version_id)
```

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `AUTO_RETRY_ON_STARTUP` | `false` | 启动时自动重试中断任务；默认关闭，由用户手动点"重试" |
| `STARTUP_RECOVERY_ENABLED` | `true` | 是否执行残留清理（建议始终开启） |

**健康检查联动**：`GET /health` 返回 `interrupted_tasks` 数量；> 0 时状态为 `degraded`，前端提示"有 N 个任务因异常中断，请重试"。

### 9.7 删除后立即禁止参与检索（★ 硬约束）

**时序要求**：`DELETE /documents/{id}` 返回 204 **之前**，必须完成：

```
[同步执行，在 HTTP 响应前]
1. UPDATE documents SET deleted_at = now WHERE id = ?
2. UPDATE citations SET is_valid = 0 WHERE document_id = ?
3. collection.delete(where={"version_id": {"$in": [该文档所有 version]}})
   → 若此步失败：仍返回 204，但记录 ERROR 日志 + 写入 pending_cleanup 队列
[异步执行]
4. 删除 chunks（或保留供引用快照使用，见 §8.3）
```

**为什么向量删除必须同步**：Chroma 删除是检索侧的唯一真实屏障。若异步，用户在删除后立即提问仍可能检索到已删内容。

**兜底**：即使 Chroma 删除失败，§9.4 的第 3 层后置过滤（`version_id ∈ eligible_ids`）仍会丢弃这些结果。**双层保护**。

### 9.8 历史引用快照与版本可追溯（★ 硬约束）

**问题**：文档被删除或版本被替换后，历史会话中的引用仍需可展示、可追溯。

**设计**：`citations` 表采用**快照冗余**（见 §3.12），存储引用发生时刻的完整信息，不依赖外键 JOIN 获取展示内容。

| 快照字段 | 作用 |
| --- | --- |
| `document_title` | 文档标题快照 |
| `semester_name` / `course_name` | 学期/课程名快照 |
| `version_no` | 版本号快照 |
| `page_no` / `section_path` | 位置快照 |
| `quote` | 原文片段快照 |
| `chunk_id` / `version_id` | 指针（可能失效） |

**展示规则**：

| 情况 | 展示 |
| --- | --- |
| 文档存在且版本存在 | 完整展示 + 可跳转 PDF |
| 文档存在但版本已删 | 展示快照 + 标注"该版本已删除" + **禁用**跳转 |
| 文档已删除 | 展示快照 + 标注"证据已失效"（`is_valid=0`） + 禁用跳转 |
| chunk 已删但文档在 | 展示快照 + 按 `page_no` 跳转（若页码有效） |

> **禁止**：因文档删除而让历史引用变成空白或报错。历史答案的可核验性是本项目的核心价值。

### 9.9 索引重建后的引用处理（★ 硬约束）

**场景**：切分参数变更或 Embedding 模型更换导致全量重建，`chunk_id` 可能变化。

**规则**：

| 重建类型 | `chunk_id` 是否变化 | 引用处理 |
| --- | --- | --- |
| 同参数重跑（reindex） | ❌ 不变（确定性 ID，见 §6.4） | 引用继续有效，无需处理 |
| 切分参数变更 | ✅ 变化 | 旧 `chunk_id` 失效；引用**仍靠快照展示**，跳转降级为按 `page_no` 定位 |
| Embedding 模型更换 | ❌ 不变（`chunk_id` 不含模型信息） | 引用继续有效；向量全量重算 |

**`chunk_id` 生成规则必须与模型无关**（见 §6.4），这是"换模型不影响引用"的前提。

**重建后的引用一致性检查**（脚本 `scripts/check_citation_integrity.py`，P1）：

```
对每条 citations：
  若 chunk_id 在当前 chunks 表中不存在 → 标记 dangling=true
  若 version_id 已删 → 标记 version_deleted=true
  统计并输出报告（不自动修复，人工决定）
```

**禁止**：索引重建时删除 `citations` 记录。引用是历史事实，不可回溯修改。

---

## 10. 文档版本管理机制

### 10.1 版本产生方式

| 方式 | 触发 | `version_no` |
| --- | --- | --- |
| 首次上传 | 新建 document | 1 |
| 上传新版本 | 用户选择"作为新版本" | `max(version_no) + 1` |
| 同文件重复上传 | sha256 命中 | 不产生新版本，返回已有 |
| 同标题不同内容 | 用户选择"新建文档" | 新 document，version_no=1 |

### 10.2 版本链与当前版本

- `documents.current_version_id` 指向最新 `ready` 版本。
- `documents.version_count` 冗余计数，避免 COUNT 查询。
- 检索默认**只检索 `current_version_id` 对应的 chunk**（避免同一内容多版本重复召回）。
- 版本对比时显式指定 `base_version_id` / `target_version_id`。

### 10.3 版本对比数据

- 基于**清洗后的段落序列**（`chunks` 的父块或段落级文本）做 `difflib.SequenceMatcher`。
- 相似度补充 `RapidFuzz.partial_ratio` 处理轻微改写。
- 结果缓存到 `document_diffs`，键为 `(base_version_id, target_version_id)`。

---

## 11. 引用可追溯性保证（核心）

### 11.1 追溯链路

```
答案中的 [1]
  → citations.citation_index = 1, message_id = M
    → citations.chunk_id → chunks.id
      → chunks.version_id → document_versions.id （精确版本）
        → document_versions.file_path → 原始文件
        → chunks.page_start / page_end （页码）
        → chunks.para_start / section_path （段落）
        → citations.quote （用于 PDF 高亮匹配）
```

### 11.2 三重定位保障

| 定位方式 | 数据来源 | 适用格式 | 精度 |
| --- | --- | --- | --- |
| **页码定位** | `chunks.page_start` | PDF | 页级精确 |
| **文本高亮** | `citations.quote` + PDF.js `findText` | PDF | 段级精确 |
| **章节+段落** | `chunks.section_path` + `para_start` | DOCX/MD/TXT | 段落级 |

### 11.3 引用有效性校验

| 校验项 | 时机 | 失败处理 |
| --- | --- | --- |
| `[n]` 是否在 `citations` 中存在 | 答案生成后 | 剥离该角标 |
| `quote` 是否能在原文中匹配 | 引用创建时 | 记录 `match_score`，< 0.8 时告警（不阻断） |
| 文档是否已删除 | 展示时 | `is_valid=0`，前端显示"证据已失效" |
| chunk 是否仍存在 | 展示时 | 用快照字段展示，标注"原文已移除" |

---

## 12. 数据字典（枚举值）

| 枚举 | 取值 | 说明 |
| --- | --- | --- |
| `documents.doc_type` | `slide` / `note` / `paper` / `exercise` / `other` | 课件/笔记/文献/习题/其他 |
| `document_versions.status` | `pending` / `parsing` / `chunking` / `embedding` / `ready` / `failed` | 处理状态 |
| `document_versions.file_ext` | `pdf` / `docx` / `md` / `txt` | 支持格式 |
| `chunks.chunk_type` | `parent` / `child` | 块粒度 |
| `knowledge_relations.relation_type` | `related_to` / `prerequisite_of` / `applied_in` / `evolves_to` / `part_of` | 关系类型 |
| `knowledge_relations.judge_method` | `cooccurrence` / `embedding` / `llm` / `rule` / `manual` | 判定方式 |
| `chat_messages.role` | `user` / `assistant` / `system` | 角色 |
| `chat_messages.status` | `streaming` / `completed` / `failed` / `degraded` | 消息状态 |
| `agent_runs.intent` | `search` / `trace` / `compare` / `locate` / `apply` / `chat` | 意图 |
| `agent_runs.status` | `running` / `succeeded` / `failed` / `degraded` | 执行状态 |
| `agent_runs.degraded_reason` | `llm_timeout` / `llm_unavailable` / `no_api_key` / `budget_exceeded` / `tool_failed` / `tool_budget_exceeded` / `timeout` / `insufficient_evidence` / `none` | 降级原因（**已扩充**，与 05 §4.6.2 一致） |
| `agent_steps.step_type` | `node` / `tool` / `llm` / `retrieval` | 步骤类型 |
| `processing_tasks.status` | `queued` / `running` / `succeeded` / `failed` / `canceled` | 任务状态 |
| `processing_tasks.task_type` | `ingest` / `reindex` / `concept_extract` / `graph_build` | 任务类型 |
| `concepts.category` | `algorithm` / `concept` / `theorem` / `tool` / `other` | 概念分类 |
| `semesters.term_no` | `1` / `2` / `3` | 上/下/短学期 |
| `users.is_active` | `0` / `1` | 用户启用状态（P1） |
| `concept_aliases.merge_method` | `manual` / `exact` / `fuzzy` / `embedding` / `embedding+llm` | 合并方式（P1 增加 `embedding+llm`） |
| `concept_merge_candidates.status` | `pending` / `confirmed` / `rejected` | 合并候选状态（P1 表） |

**`degraded_reason` 完整取值与触发条件对照**（与 [05 §4.6.2](./05-agent-design.md#462-额度耗尽--工具失败--网络超时的降级行为) 严格一致）：

| 取值 | 触发条件 |
| --- | --- |
| `llm_timeout` | DeepSeek 请求超时 |
| `llm_unavailable` | 连接失败 / 401 / 403 / 429 重试耗尽 |
| `no_api_key` | 未配置 `DEEPSEEK_API_KEY` |
| `budget_exceeded` | LLM 调用额度耗尽 / 402 余额不足 / 每日上限 |
| `tool_failed` | 工具执行异常或全部工具失败 |
| `tool_budget_exceeded` | 工具调用次数达上限 |
| `timeout` | 问答总超时（90 s） |
| `insufficient_evidence` | 证据不足且重试耗尽（见 05 §4.5.5） |
| `none` | 正常（不降级） |

---

## 13. 数据量估算

| 表 | 单条大小（估） | 预计条数 | 总大小（估） |
| --- | --- | --- | --- |
| `users` | 300 B | 1（P0）/ ≤ 10（P1） | 可忽略 |
| `semesters` | 300 B | 8 | 2 KB |
| `courses` | 300 B | 60 | 18 KB |
| `documents` | 500 B | 300 | 150 KB |
| `document_versions` | 600 B | 400 | 240 KB |
| `chunks` | 1.5 KB（含文本） | 40,000 | 60 MB |
| `concepts` | 300 B | 3,000 | 900 KB |
| `concept_occurrences` | 200 B | 60,000 | 12 MB |
| `knowledge_relations` | 500 B | 10,000 | 5 MB |
| `citations` | 800 B | 20,000 | 16 MB |
| `agent_steps` | 500 B | 50,000 | 25 MB |
| **SQLite 合计** | — | — | **≈ 120 MB** |
| Chroma 向量 | 1024 dim × 4 B ≈ 4 KB + 索引开销 ≈ 6 KB | 40,000 | **≈ 240 MB** |

> 以上为**估算值**，实际以压测为准。单机 330 GB 可用空间充足。

---

## 14. 待验证事项

| 编号 | 事项 | 验证方式 |
| --- | --- | --- |
| V-01 | Qwen3-Embedding-0.6B 实际向量维度 | 加载模型后读取 |
| V-02 | ChromaDB `where` 过滤在 4 万条下的性能 | 压测 |
| V-03 | SQLite WAL 并发读写稳定性 | 并发入库 + 查询测试 |
| V-04 | `chunks` 表 4 万条的模糊查询（title 搜索）性能 | `EXPLAIN QUERY PLAN` |
| V-05 | `rank-bm25` 内存索引 vs SQLite FTS5（内存/耗时/质量） | 内存占用与检索耗时测试 |
| V-06 | PDF 页码与 `pypdf` `reader.pages` 索引的 0/1 基差异 | 抽样核对（pypdf 为 0 基，存为 1 基） |
| V-38 | `user_id` 预留列在单用户模式下是否引入查询开销 | `EXPLAIN QUERY PLAN` 对比有/无索引 |
| V-39 | 重启自检清理残留任务的耗时（大量僵尸任务时） | 构造 100 个中断任务测试 |

---

## 16. 多用户扩展预留（★ 本期不实现逻辑，但预留结构）

### 16.1 定位与边界

| 项 | 说明 |
| --- | --- |
| **P0 阶段** | **本地单用户模式**，不做登录、不做鉴权、不做数据隔离校验 |
| **预留内容** | `users` 表结构、各表的 `user_id` 列、向量 metadata 的 `user_id` 字段、API 依赖注入桩 |
| **P1 阶段** | 核心功能稳定后，视进度实现基础登录注册与数据隔离 |
| **明确不做** | 短信验证码、邮箱验证、第三方登录、角色权限（RBAC）、组织/团队、配额管理 |

> **关键设计原则**：预留的是**数据结构与接口形状**，不是**运行时逻辑**。P0 阶段所有查询**不**加 `user_id` 过滤条件，`user_id` 统一写入固定值 `DEFAULT_USER_ID`（见 §16.4）。

### 16.2 `users` 表结构（建表，但 P0 只有一行）

```sql
CREATE TABLE users (
    id              TEXT PRIMARY KEY,              -- UUID v4
    username        TEXT NOT NULL UNIQUE,          -- 登录名，3~32 字符
    password_hash   TEXT,                          -- Argon2id 哈希；P0 为 NULL
    display_name    TEXT,                          -- 显示名
    is_active       INTEGER NOT NULL DEFAULT 1,    -- 是否启用
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    last_login_at   TEXT                           -- 最后登录时间
);

CREATE UNIQUE INDEX idx_users_username ON users(username);
```

| 字段 | P0 取值 | 说明 |
| --- | --- | --- |
| `id` | 固定 `00000000-0000-4000-8000-000000000001` | 本地默认用户 |
| `username` | `local` | — |
| `password_hash` | `NULL` | P0 无密码 |
| `display_name` | `本地用户` | — |

> **为什么现在就建表**：避免 P1 引入时对 18 张表做大规模迁移。建表成本极低，迁移成本极高。

### 16.3 `user_id` 归属设计（★ 各表隔离方案）

| 表 | 是否加 `user_id` | 归属语义 | 隔离方式 |
| --- | --- | --- | --- |
| `users` | —（自身） | — | — |
| `semesters` | ✅ | 学期属于某用户 | `WHERE user_id = ?` |
| `courses` | ✅（冗余） | 课程属于某用户（与 semester 一致） | 冗余存储便于直接过滤，避免 JOIN |
| `documents` | ✅（冗余） | 文档属于某用户（与 course 一致） | 同上 |
| `document_versions` | ❌（通过 document 推导） | — | JOIN `documents` 过滤 |
| `chunks` | ✅（冗余） | 块属于某用户 | **检索必需**，避免检索后大量 JOIN |
| `concepts` | ✅ | 概念属于某用户 | 不同用户的概念库完全隔离 |
| `concept_aliases` | ✅（冗余） | — | 与 concept 一致 |
| `knowledge_relations` | ✅ | 关系属于某用户 | — |
| `concept_occurrences` | ✅（冗余） | — | 与 concept 一致 |
| `chat_sessions` | ✅ | 会话属于某用户 | — |
| `chat_messages` | ❌（通过 session 推导） | — | JOIN `chat_sessions` |
| `citations` | ✅（冗余） | 引用属于某用户 | 便于"我的引用"统计 |
| `agent_runs` | ✅ | 执行记录属于某用户 | — |
| `agent_steps` | ❌（通过 run 推导） | — | JOIN `agent_runs` |
| `processing_tasks` | ✅（冗余） | 任务属于某用户 | 便于按用户限流 |
| `document_diffs` | ❌（通过 document 推导） | — | JOIN |
| `system_settings` | ❌（全局） | 系统级配置 | 不含个人数据 |

**冗余 `user_id` 的理由**：检索链路（Chroma → chunks）无法承受每步 JOIN。在 `chunks` 上直接存 `user_id`，使 `WHERE user_id = ? AND version_id IN (...)` 成为单表条件。

### 16.4 向量索引隔离方案（Chroma）

**方案选择**：

| 方案 | 说明 | 优点 | 缺点 | 采用 |
| --- | --- | --- | --- | --- |
| A. 单 collection + metadata 过滤 | 所有用户共用一个 collection，`where={"user_id": ...}` | 简单，无需动态建 collection | 用户多时过滤后召回率下降 | ✅ **P1 采用** |
| B. 每用户一个 collection | `xuemai_chunks_{user_id}` | 隔离彻底，检索快 | collection 数量膨胀，运维复杂 | ❌ |
| C. 每用户一个 Chroma 实例 | 独立目录 | 完全隔离 | 资源浪费 | ❌ |

**采用方案 A**，理由：本系统面向个人/小团队（≤ 10 用户），单 collection + metadata 过滤足够；Chroma 的 `where` 过滤在万级数据下性能可接受。

**metadata 新增字段**：

```python
{
    "user_id": "00000000-0000-4000-8000-000000000001",  # P0 固定值
    "semester_id": "...",
    "course_id": "...",
    "document_id": "...",
    "version_id": "...",
    "chunk_type": "child",
    # ... 其余字段不变
}
```

**检索调用变化**（P1 启用后）：

```python
where = {
    "$and": [
        {"user_id": {"$eq": current_user.id}},   # ← P1 新增
        {"version_id": {"$in": eligible_version_ids}},
        {"chunk_type": {"$eq": "child"}},
    ]
}
```

> **P0 阶段（★ 阶段四修订：必须加过滤条件）**：`user_id` 条件**必须加**，值为默认用户的固定 UUID。
> 理由见 §16.3.1。这与旧设计"P0 不加条件"相反，是队长的明确决策。

#### 16.4.1 P0 检索必须带 `user_id` 过滤（★ 阶段四新增强制要求）

**决策**：P0 虽为本地单用户，但**所有业务查询与向量检索从第一行代码起就必须带 `user_id` 过滤**，不得留到 P1 再补。

**理由**：

| # | 理由 |
| --- | --- |
| 1 | **补过滤比重写检索链路便宜**。若 P0 不写，P1 需改遍所有 repository、检索、图谱查询、引用查询，回归测试成本远高于一开始就写。 |
| 2 | **避免"忘记加"的系统性风险**。一旦某处漏加，就是越权漏洞，且很难通过测试发现（单用户时数据都一样）。 |
| 3 | **形成肌肉记忆与代码惯例**。让"每个查询都带 user_id"成为不可省略的模板。 |
| 4 | **Chroma metadata 一旦写入无法轻易改**。P0 就写入 `user_id`，P1 无需重建向量。 |

**P0 默认用户**：

| 项 | 值 |
| --- | --- |
| `DEFAULT_USER_ID` | `00000000-0000-4000-8000-000000000001`（固定 UUID，写在常量中） |
| `DEFAULT_USERNAME` | `local` |
| `DEFAULT_DISPLAY_NAME` | `本地用户` |
| 创建时机 | 数据库初始化时插入（`users` 表的第一行） |
| 密码 | P0 **不设密码**，`password_hash` 为 `NULL` |

**★ 禁止信任客户端传入的 `user_id`**：

| 错误做法 | 为什么错 |
| --- | --- |
| 从请求体读 `user_id` | 客户端可任意伪造，等于没有隔离 |
| 从 query 参数读 `user_id` | 同上 |
| 从 `localStorage` 读 `user_id` 后传给后端 | 前端可改，不可信 |
| 只在列表接口过滤，详情接口不过滤 | 详情可通过 ID 遍历越权 |

**正确做法**：

```python
# P0：固定默认用户，与请求内容无关
async def get_current_user() -> User:
    return DEFAULT_LOCAL_USER

# 所有查询必须显式带上 user_id
def list_semesters(db: Session, user: User) -> list[Semester]:
    return db.scalars(
        select(Semester).where(Semester.user_id == user.id)
    ).all()
```

### 16.5 认证技术方案（P1，本期仅设计）

| 项 | 选型 | 说明 |
| --- | --- | --- |
| 认证方式 | **JWT**（HS256） | 无状态，适合单机部署；`access_token` 有效期 24 h |
| 密码哈希 | **Argon2id** | 通过 `argon2-cffi` 库；参数：`time_cost=3, memory_cost=65536, parallelism=4` |
| Token 存储（前端） | `httpOnly` Cookie 优先；若跨域不便则用 `localStorage` + `Authorization: Bearer` | 见 08 §17 |
| 刷新机制 | **不做 refresh token**（单机场景，24 h 后重新登录即可） | 降低复杂度 |
| 密码策略 | 最少 8 字符，无复杂度强制（比赛演示友好） | — |
| 会话失效 | 修改密码后旧 token 仍有效至过期（可接受） | — |

**依赖记录**：

| 包 | 用途 | 许可证 | 状态 |
| --- | --- | --- | --- |
| `python-jose[cryptography]` 或 `pyjwt` | JWT 签发/校验 | MIT | **待队长确认选型** |
| `argon2-cffi` | Argon2id 哈希 | MIT | 待引入 |

> **P0 不安装这些依赖**，仅在 P1 启用时加入 `pyproject.toml`。

### 16.6 服务端权限校验要求（P1 强制）

多用户模式启用后，**所有**涉及个人数据的接口必须做服务端校验，禁止仅靠前端隐藏：

| 接口类型 | 校验规则 |
| --- | --- |
| 列表类（`GET /semesters` 等） | 强制 `WHERE user_id = current_user.id` |
| 详情类（`GET /documents/{id}`） | 校验资源 `user_id` 与当前用户一致，不一致返回 **404**（不返回 403，避免泄露资源存在性） |
| 修改/删除类 | 同上 |
| 检索类（`POST /search`、`POST /chat`） | 强制在候选集查询与 Chroma `where` 中加入 `user_id` |
| 图谱类 | 概念、关系、occurrence 全部按 `user_id` 过滤 |
| 引用类（`GET /citations/{id}`） | 校验 `citations.user_id` |

**实现方式**：FastAPI 依赖注入

```python
# P0：桩函数，永远返回默认用户
async def get_current_user() -> User:
    return DEFAULT_LOCAL_USER

# P1：真实校验
async def get_current_user(credentials = Depends(oauth2_scheme)) -> User:
    payload = decode_jwt(credentials.credentials)
    user = await user_repo.get(payload["sub"])
    if not user or not user.is_active:
        raise HTTPException(401, "UNAUTHORIZED")
    return user
```

> **P0 与 P1 的代码差异仅在 `get_current_user` 的实现**，所有路由签名不变。这是预留设计的核心价值。

#### 16.6.1 P0 用户归属过滤落点清单（★ 阶段四新增，逐项必须落实）

以下每个位置在 P0 实现时**都必须**带 `user_id` 过滤，缺一不可。此清单作为代码评审的检查项。

| # | 落点 | 具体位置 | 过滤方式 | P0 状态 |
| --- | --- | --- | --- | --- |
| U-01 | **学期查询** | `services/semester_service.py` | `WHERE semesters.user_id = ?` | 待实现 |
| U-02 | **课程查询** | `services/course_service.py` | `WHERE courses.user_id = ?` | 待实现 |
| U-03 | **文档列表** | `services/document_service.py` | `WHERE documents.user_id = ?` | 待实现 |
| U-04 | **文档详情** | 同上 | `WHERE id = ? AND user_id = ?`，不匹配返回 **404** | 待实现 |
| U-05 | **文档版本** | `services/version_service.py` | `JOIN documents ON ... AND documents.user_id = ?` | 待实现 |
| U-06 | **文本块查询** | `services/chunk_service.py` | `WHERE chunks.user_id = ?`（冗余列，免 JOIN） | 待实现 |
| U-07 | **Chroma 向量检索** | `rag/retrieval/vector_retriever.py` | `where={"user_id": {"$eq": user_id}}` | 待实现 |
| U-08 | **BM25 语料构建** | `rag/retrieval/bm25_retriever.py` | 加载语料时 `WHERE chunks.user_id = ?` | 待实现 |
| U-09 | **RRF 融合输入** | `rag/retrieval/fusion.py` | 只接受已过滤的两路结果 | 待实现 |
| U-10 | **聊天会话列表** | `services/chat_service.py` | `WHERE chat_sessions.user_id = ?` | 待实现 |
| U-11 | **聊天消息** | 同上 | `JOIN chat_sessions ON ... AND chat_sessions.user_id = ?` | 待实现 |
| U-12 | **引用查询** | `services/citation_service.py` | `WHERE citations.user_id = ?` | 待实现 |
| U-13 | **概念列表/详情** | `knowledge_graph/concept_service.py` | `WHERE concepts.user_id = ?` | 待实现 |
| U-14 | **关系查询** | `knowledge_graph/relation_service.py` | `WHERE knowledge_relations.user_id = ?` | 待实现 |
| U-15 | **概念出现位置** | 同上 | `WHERE concept_occurrences.user_id = ?` | 待实现 |
| U-16 | **图谱遍历** | `knowledge_graph/graph_service.py` | BFS 每跳都加 `user_id` 条件 | 待实现 |
| U-17 | **概念时间线** | 同上 | `WHERE concepts.user_id = ?` | 待实现 |
| U-18 | **智能体检索工具** | `agent/tools/retrieval_tools.py` | 工具签名必须含 `user_id`，从 state 取，不从 LLM 参数取 | 待实现 |
| U-19 | **智能体图谱工具** | `agent/tools/graph_tools.py` | 同上 | 待实现 |
| U-20 | **智能体执行记录** | `agent/graph.py` | `agent_runs.user_id = ?` | 待实现 |
| U-21 | **处理任务** | `services/task_service.py` | `WHERE processing_tasks.user_id = ?` | 待实现 |
| U-22 | **统计接口** | `services/stats_service.py` | 所有 COUNT 加 `user_id` 条件 | 待实现 |
| U-23 | **Chroma metadata 写入** | `rag/embedding/indexer.py` | 每条向量 metadata 含 `user_id` | 待实现 |
| U-24 | **系统配置接口** | `api/v1/settings.py` | 全局配置，**不含个人数据**，无需过滤 | 不适用 |

**★ 智能体工具的特别约束（U-18/U-19）**：

智能体工具由 LLM 决定调用时机与参数，因此 **`user_id` 绝不能作为工具的可选参数暴露给 LLM**。正确做法：

```python
# 正确：user_id 从图的 state 注入，LLM 无法篡改
async def search_knowledge(
    query: str,
    state: AgentState,          # ← user_id 从这里取
    top_k: int = 8,
) -> list[SearchResult]:
    user_id = state["user_id"]  # 由入口节点写入，不来自 LLM
    ...

# 错误：把 user_id 作为 LLM 可填的参数
# async def search_knowledge(query: str, user_id: str, ...) -> ...   # ← 禁止
```

**验证方式**：

| 检查项 | 方法 |
| --- | --- |
| 每个查询都带 `user_id` | 代码评审逐项对照 U-01 ~ U-24 |
| 无法通过客户端篡改 | 构造带伪造 `user_id` 的请求，确认结果不变 |
| 详情接口越权返回 404 | 构造不存在/他人资源的 ID，确认返回 404 而非 403 或 200 |
| Chroma 过滤生效 | 写入两个不同 `user_id` 的向量，确认检索只返回当前用户 |

> **阶段四状态**：数据库表尚未创建，以上 24 项均**未实现**。此清单作为阶段五实现时的强制对照表，不得省略。

### 16.7 数据迁移路径（P0 → P1）

| 步骤 | 操作 | 风险 |
| --- | --- | --- |
| 1 | 创建 `users` 表并插入默认用户 | 无（表已存在，仅插入） |
| 2 | 为各表添加 `user_id` 列（若 P0 未加） | SQLite `ALTER TABLE ADD COLUMN` 支持，但默认值需回填 |
| 3 | 回填所有现有数据 `user_id = DEFAULT_USER_ID` | 全表 UPDATE，数据量小可接受 |
| 4 | 为 Chroma metadata 回填 `user_id` | 需遍历更新，或重建向量 |
| 5 | 替换 `get_current_user` 实现 | 需回归测试全部接口 |

> **本设计的价值**：若 P0 阶段就写入 `user_id`（本设计已要求），则步骤 2、4 **无需执行**，迁移只剩步骤 1、3、5。

### 16.8 P0 阶段明确不做的多用户相关工作

| 不做项 | 原因 |
| --- | --- |
| 登录/注册页面 | P1 |
| JWT 签发与校验 | P1 |
| 密码哈希 | P1 |
| 前端路由守卫 | P1 |
| 用户切换 UI | P1 |
| 配额/限流 | 不实现 |

> **★ 重要修正（阶段四）**：旧版本此处列有"数据隔离查询条件 — P1（P0 不加 `WHERE user_id`）"，该条**已删除**。
> 按队长决策，**P0 必须加 `user_id` 过滤**，详见 §16.3.1 与 §16.6.1。

### 16.9 P0 必须做的用户相关工作（★ 与 16.8 对照）

| 必做项 | 说明 | 状态 |
| --- | --- | --- |
| `users` 表建表 | 18 张表之一 | 待实现 |
| 插入默认用户 | 固定 UUID，P0 无密码 | 待实现 |
| `get_current_user()` 桩函数 | 恒返回默认用户 | 待实现 |
| 各表 `user_id` 列 | 见 §16.3 | 待实现 |
| **所有查询带 `user_id` 过滤** | 见 §16.6.1 的 24 个落点 | 待实现 |
| Chroma metadata 写入 `user_id` | 避免 P1 重建向量 | 待实现 |
| 前端不传 `user_id` | 前端根本不接触该字段 | 待实现 |

---

## 15. 相关文档

- [02 系统架构](./02-system-architecture.md)
- [04 RAG 设计](./04-rag-design.md)（切分策略与 Chroma 使用）
- [06 知识脉络设计](./06-knowledge-graph-design.md)（概念与关系表的使用）
- [07 API 契约](./07-api-contract.md)（数据模型对应的响应结构）
