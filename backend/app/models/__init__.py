"""ORM 模型注册中心。

★ 为什么需要集中导入：
   `Base.metadata.create_all()` 只能看到**已被导入**的模型类。
   若某个模型模块从未被导入，它对应的表**不会**被创建，
   而且不会报错——这是最隐蔽的一类缺陷（表缺失 → 运行时才炸）。

   因此本模块作为**唯一注册点**：`app.core.schema_init` 只导入
   `app.models`，由本文件负责导入全部模型，保证 `metadata` 完整。

★ 19 张表（18 张阶段六设计表 + 2027-01 新增的 `study_sites`，见 03 §3.19）：

| # | 表名 | 模型类 | 文件 |
| --- | --- | --- | --- |
| 0 | `users` | `User` | `user.py` |
| 1 | `semesters` | `Semester` | `semester.py` |
| 2 | `courses` | `Course` | `course.py` |
| 3 | `documents` | `Document` | `document.py` |
| 4 | `document_versions` | `DocumentVersion` | `document.py` |
| 5 | `chunks` | `Chunk` | `chunk.py` |
| 6 | `concepts` | `Concept` | `concept.py` |
| 7 | `concept_aliases` | `ConceptAlias` | `concept.py` |
| 8 | `knowledge_relations` | `KnowledgeRelation` | `relation.py` |
| 9 | `concept_occurrences` | `ConceptOccurrence` | `concept.py` |
| 10 | `chat_sessions` | `ChatSession` | `chat.py` |
| 11 | `chat_messages` | `ChatMessage` | `chat.py` |
| 12 | `citations` | `Citation` | `citation.py` |
| 13 | `agent_runs` | `AgentRun` | `agent.py` |
| 14 | `agent_steps` | `AgentStep` | `agent.py` |
| 15 | `processing_tasks` | `ProcessingTask` | `task.py` |
| 16 | `document_diffs` | `DocumentDiff` | `diff.py` |
| 17 | `system_settings` | `SystemSetting` | `settings.py` |
| 18 | `study_sites` | `StudySite` | `study_site.py` |
"""

from __future__ import annotations

from app.models.agent import AgentRun, AgentStep
from app.models.base import Base
from app.models.chat import ChatMessage, ChatSession
from app.models.chunk import Chunk
from app.models.citation import Citation
from app.models.concept import Concept, ConceptAlias, ConceptOccurrence
from app.models.course import Course
from app.models.diff import DocumentDiff
from app.models.document import Document, DocumentVersion
from app.models.relation import KnowledgeRelation
from app.models.semester import Semester
from app.models.settings import SystemSetting
from app.models.study_site import StudySite
from app.models.task import ProcessingTask
from app.models.user import User

#: 期望的表名集合（用于启动/健康检查自检与测试断言）
EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "users",
        "semesters",
        "courses",
        "documents",
        "document_versions",
        "chunks",
        "concepts",
        "concept_aliases",
        "knowledge_relations",
        "concept_occurrences",
        "chat_sessions",
        "chat_messages",
        "citations",
        "agent_runs",
        "agent_steps",
        "processing_tasks",
        "document_diffs",
        "system_settings",
        "study_sites",
    }
)

#: 含 `user_id` 的业务表
#:
#: ★ 第三轮变更：`document_versions` 加入本集合。
#:   它原本被设计为"派生表"（通过 `document_id` 间接归属），
#:   但用户范围内哈希去重要求版本自身携带 `user_id`，
#:   且复合外键 `(user_id, document_id)` 需要它作为成员列。
USER_SCOPED_TABLES: frozenset[str] = frozenset(
    {
        "semesters",
        "courses",
        "documents",
        "document_versions",
        "chunks",
        "concepts",
        "concept_aliases",
        "knowledge_relations",
        "concept_occurrences",
        "chat_sessions",
        "citations",
        "agent_runs",
        "processing_tasks",
        "study_sites",
    }
)

__all__ = [
    "EXPECTED_TABLES",
    "USER_SCOPED_TABLES",
    "AgentRun",
    "AgentStep",
    "Base",
    "ChatMessage",
    "ChatSession",
    "Chunk",
    "Citation",
    "Concept",
    "ConceptAlias",
    "ConceptOccurrence",
    "Course",
    "Document",
    "DocumentDiff",
    "DocumentVersion",
    "KnowledgeRelation",
    "ProcessingTask",
    "Semester",
    "StudySite",
    "SystemSetting",
    "User",
]
