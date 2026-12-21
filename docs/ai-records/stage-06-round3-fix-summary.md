# 阶段六 · 第三轮阻塞缺陷修复与验收收尾

> 日期：2026-12-20
> 分支：`feature/leader-core-backend`
> HEAD：`1a02b01a54da22e1674bbc824d57f57fd40551b8`
> 执行者：队长（AI 辅助）
> 边界：只处理已确认的阻塞缺陷、数据保留策略、测试隔离、必要一致性问题与验收报告修正。
> **未进入阶段七；未提交、未推送、未合并。**

---

## 1. 执行前状态（核对基线）

| 项 | 值 | 核对结果 |
| --- | --- | --- |
| 分支 | `feature/leader-core-backend` | ✅ 一致 |
| HEAD | `1a02b01a54da22e1674bbc824d57f57fd40551b8` | ✅ 一致 |
| `git status --porcelain` | 77 项（7 已跟踪修改 + 70 未跟踪） | ✅ 一致 |
| `git diff --stat` | 7 files changed, 441 insertions(+), 56 deletions(-) | ✅ 一致 |
| `git diff --check` | 无输出（exit 0） | ✅ 一致 |

**执行前测试基线**：1165 passed / 12 skipped / 6 xfailed。

---

## 2. 五项队长决策执行结果

| 决策 | 内容 | 执行结果 |
| --- | --- | --- |
| **一** | 跨用户哈希去重采用方案 A（`document_versions` 加 `user_id`，全局唯一改用户范围唯一，查询限定用户，归属由复合外键强制） | ✅ **完整实现**，见 §3 |
| **二** | 硬删除保留必要引用历史快照（可空外键 + `ON DELETE SET NULL` + 独立快照） | ✅ **完整实现**，见 §8 |
| **三** | 四层健康检查不改 `/health` 公开契约，保留 `schema_check.py` 分层能力 | ✅ **未改契约**；`openapi.yaml` 零改动；冒烟验证 `/health` 结构不变 |
| **四** | 暂不全局重构 settings，保留现有隔离修复，允许最小必要修改 | ✅ **未重构**；仅在 `conftest.py` 增加取证基线，未改 `config.py` |
| **五** | 解析器接口仍为候选，不得定为最终公共契约 | ✅ **未改动** `app/parsers/`；`docs/contracts/parser-interface.md` 保持"候选"状态 |

---

## 3. 跨用户去重修复结果（D.1）

### 3.1 缺陷原貌

用户 B 上传与用户 A 相同内容的文件时：
- 去重查询只按 `sha256` 匹配，**未限定用户**；
- 命中 A 的版本后，把 **A 的 `document_id`、标题、`course_id`** 返回给 B（跨用户信息泄露）；
- 同时 B 的资料**根本没有入库**（功能缺陷）。

### 3.2 修复内容

| 层次 | 改动 |
| --- | --- |
| **模型层** | `DocumentVersion` 新增 `user_id`（NOT NULL，无默认值）；`sha256` 去掉 `unique=True`；唯一约束改为 `UNIQUE(user_id, sha256)`；`document_id` 单列外键改为复合外键 `(user_id, document_id) → documents(user_id, id)`；新增 `ix_versions_user`、`ix_versions_user_sha` |
| **父表** | `Document` 新增 `UNIQUE(user_id, id)`（SQLite 复合外键要求父键有唯一索引，否则报 `foreign key mismatch`） |
| **查询层** | `_find_version_by_sha(session, *, user_id, sha256)` 改为关键字参数、`user_id` **必填无默认值**；查询同时限定 `DocumentVersion.user_id` 与 `Document.user_id` |
| **写入层** | `upload_document` / `upload_version` 创建版本时显式传 `user_id` |
| **并发兜底** | 版本 flush 包在 `session.begin_nested()`（SAVEPOINT）中；`IntegrityError` 后做**用户范围内**回退查询 → `session.rollback()` → 返回 `duplicate=True`；回退查不到则 `raise`（**不掩盖真实错误**） |

### 3.3 两层一致性保证

1. **应用层**：所有去重查询显式带 `user_id`。
2. **数据库层**：复合外键 `(user_id, document_id) → documents(user_id, id)` 保证"版本的 `user_id` 必须等于其文档的 `user_id`"。

**为什么不能只加列 + 应用层校验**：应用层过滤会因代码遗漏、并发、未来新增的写入路径而失效；复合外键是唯一可靠的强制约束。

### 3.4 测试证据

`tests/unit/test_dedup_cross_user.py` — **9 passed**（原为 3 passed + 6 xfailed，6 个 xfail 已全部转为正常通过）。

---

## 4. 数据库结构变化

### 4.1 `document_versions`

| 变更 | 前 | 后 |
| --- | --- | --- |
| `user_id` | 不存在 | `TEXT NOT NULL`，FK → `users.id` ON DELETE RESTRICT |
| `document_id` | 单列 FK → `documents.id` CASCADE | 复合 FK `(user_id, document_id)` → `documents(user_id, id)` CASCADE |
| `sha256` | `UNIQUE`（全局） | `UNIQUE(user_id, sha256)`（用户范围） |
| 索引 | `ix_versions_document`、`ix_versions_status` | 增加 `ix_versions_user`、`ix_versions_user_sha` |

### 4.2 `documents`

| 变更 | 内容 |
| --- | --- |
| 新增 | `UNIQUE(user_id, id)` — 复合外键的父键要求，**不是冗余设计** |

### 4.3 `citations`

| 字段 | 前 | 后 |
| --- | --- | --- |
| `version_id` | `NOT NULL` + CASCADE | **可空** + `SET NULL` |
| `document_id` | `NOT NULL` + CASCADE | **可空** + `SET NULL` |
| `semester_id` | `NOT NULL` + CASCADE | **可空** + `SET NULL` |
| `course_id` | `NOT NULL` + CASCADE | **可空** + `SET NULL` |
| `version_no` | 不存在 | `INTEGER NULL`（快照，设计 §9.8 要求） |
| `source_available` | 不存在 | `INTEGER NOT NULL DEFAULT 1` + CHECK(0,1) |
| `message_id` | CASCADE | **保持 CASCADE**（见 §8.3） |

**表数量不变**：仍为 **18 张**（冒烟实测确认）。

---

## 5. 用户归属约束

### 5.1 版本归属必须与文档归属一致

由**复合外键**在数据库层强制：

```sql
CONSTRAINT fk_versions_document_owner
    FOREIGN KEY (user_id, document_id)
    REFERENCES documents (user_id, id) ON DELETE CASCADE
```

若试图创建"版本的 `user_id` 与文档的 `user_id` 不一致"的记录，SQLite 直接拒绝。

### 5.2 隔离表清单更新

`USER_SCOPED_TABLES` 加入 `document_versions`（原被设计为"派生表"，现需自身携带 `user_id`）。

`TABLES_WITHOUT_USER_ID` 移除 `document_versions`。

### 5.3 跨用户行为不变

- 跨用户访问仍返回 **404 而非 403**（不泄露资源存在性）。
- P0 单用户场景下，所有查询仍必须带 `user_id`。

---

## 6. 物理文件存储及删除策略

### 6.1 存储布局（未变）

```
storage/documents/{sha256[:2]}/{sha256}.{ext}
```

数据库存相对路径 `documents/{sha256[:2]}/{sha256}.{ext}`。

### 6.2 内容寻址的必然结果

不同用户上传相同内容 → **同一个物理文件**（这是设计意图，节省空间）。

### 6.3 硬删除策略（本轮修复）

**修复的缺陷**：原 `delete_document(hard=True)` **无条件**删除物理文件，会误删他人仍在使用的文件（跨用户数据破坏）。

**修复后逻辑**：

```python
still_referenced = session.scalar(
    select(func.count(DocumentVersion.id)).where(
        DocumentVersion.file_path == version.file_path,
        DocumentVersion.id.not_in(version_ids),   # 排除本次要删除的版本自身
    )
)
if still_referenced:
    logger.info("保留物理文件（仍被 %d 个其他版本引用）version=%s", ...)
    continue
try:
    delete_stored_file(_storage_root(), version.file_path)
except Exception:
    logger.warning("原始文件删除失败，可能残留孤儿文件 version=%s path=%s", ...)
```

**关键点**：
- 删除前**必须**检查其他版本是否引用同一 `file_path`。
- 删除失败**只记 WARNING**，不中断数据库删除（跨存储系统无原子事务）。
- 只有**最后一个引用**被删除时，物理文件才删除。

### 6.4 软删除策略（本轮收紧）

| 项 | 前 | 后 |
| --- | --- | --- |
| 物理文件 | 保留 | **保留**（未变） |
| 普通下载 | **200 可下载** | **404**（收紧） |
| 管理/恢复路径 | 无 | `include_deleted=True` 显式放开 |
| 参与检索 | 禁止 | 禁止（未变） |

**收紧依据**：设计文档**未授权**"软删除后仍可普通下载"。
- §9.7 要求删除后立即禁止参与检索；
- §8.3 把"可下载"与"引用快照可展示"区分开；
- §9.8 的历史引用可核验性由 `quote`/`document_title`/`page_no` 等**快照字段**保证，**不需要**再打开原始文件。

**契约影响说明**：`openapi.yaml` **未修改**。这是**实现层收紧**——契约只声明"文件下载"接口存在及其成功响应，未承诺"软删除后仍返回 200"。因此不需要改契约，但**必须**在报告中记录此行为变化（见 §20）。

---

## 7. 迁移方案及临时库验证

### 7.1 方案位置

| 文件 | 作用 |
| --- | --- |
| `backend/app/core/migrations/__init__.py` | 迁移包说明与用法 |
| `backend/app/core/migrations/round3.py` | 迁移实现（探测、备份、执行、校验） |
| `scripts/migrate_round3.py` | 命令行入口 |

**为什么手写而非 Alembic**：`AGENTS.md` §2.1 明确禁止 Alembic（MVP 用 `create_all` + 手写迁移脚本）。

### 7.2 SQLite 的能力边界（必须重建表的原因）

SQLite **不支持**：
- `ALTER TABLE ... DROP CONSTRAINT`
- 修改列的可空性
- 修改外键的 `ON DELETE` 动作

因此凡涉及"删唯一约束 / 改 NOT NULL / 改 ON DELETE"的变更，必须走 **建新表 → 搬数据 → 删旧表 → 重命名** 四步。

### 7.3 迁移顺序的关键陷阱（本轮实际踩到并修复）

**错误做法**：先重建 `documents`，再重命名 `document_versions`。

**后果**：SQLite 的 `ALTER TABLE ... RENAME TO` 会**自动改写**其他表中指向它的外键。`documents` 中指向 `document_versions` 的外键被改写成指向 `document_versions__old`，DROP 后留下**悬空外键**——实测 `PRAGMA foreign_key_check` 报 3 条违规。

**正确做法**：
1. 先**全部**重命名目标表为 `__old`；
2. 再按依赖顺序重建新表并复制数据；
3. 最后统一 DROP 所有 `__old` 表。

### 7.4 迁移安全设计

| 机制 | 实现 |
| --- | --- |
| **默认演练** | 不传 `--execute` 时只检测，不写任何数据 |
| **强制备份** | `--execute` 必须同时提供 `--backup-dir`；备份用 SQLite 官方 `Connection.backup()` API（WAL 模式下文件复制会丢数据） |
| **前提检查** | 存在**孤儿版本**（无所属文档）或**同用户重复 sha256** 时**停止迁移**，不猜测归属、不静默丢弃 |
| **单事务** | `BEGIN IMMEDIATE` ... `COMMIT`，失败自动 `ROLLBACK` |
| **行数校验** | 每张表迁移前后行数必须完全一致 |
| **完整性校验** | `PRAGMA foreign_key_check` + `PRAGMA integrity_check` |
| **索引重建** | 重建表会丢弃索引，必须在同一事务内显式重建（13 个） |
| **幂等** | `is_migrated()` 识别已迁移库，跳过且不产生新备份 |
| **版本记录** | 写入 `system_settings.schema_migration` |

### 7.5 13 项要求的验证覆盖

`tests/unit/test_migration_round3.py` — **27 passed**。

| # | 要求 | 覆盖测试 |
| --- | --- | --- |
| 1 | 检查旧数据库结构 | `test_detects_need_on_old_schema`、`test_old_schema_has_global_sha_unique`、`test_old_schema_lacks_user_id` |
| 2 | 说明迁移前提 | `test_orphan_version_blocks_migration`、`test_duplicate_sha_in_same_user_blocks` |
| 3 | 明确备份要求 | `test_execute_requires_backup_dir`、`test_backup_created_before_migration` |
| 4 | `user_id` 回填 | `test_user_id_backfilled_from_document` |
| 5 | 归属一致性检查 | `TestOwnershipConsistencyCheck`（3 项） |
| 6 | 旧唯一约束处理 | `test_global_sha_unique_removed` |
| 7 | 表重建与外键 | `test_composite_foreign_key_created` |
| 8 | 索引与触发器 | `test_indexes_recreated` |
| 9 | 记录数量验证 | `test_row_counts_preserved` |
| 10 | `foreign_key_check` | `test_foreign_key_check_passes` |
| 11 | 数据库完整性 | `test_integrity_check_passes` |
| 12 | 失败恢复 | `test_rollback_on_failure` |
| 13 | 重复执行安全 | `TestMigrationIdempotency`（3 项） |

### 7.6 真实数据库演练结果（只读）

```
$ .\.venv\Scripts\python.exe ..\scripts\migrate_round3.py --db data\xuemai.db

需要迁移: True
已迁移过: False
[PASS] detect: document_versions 缺 user_id 列; document_versions 仍存在全局 UNIQUE(sha256);
              citations.version_id 仍为 NOT NULL ...; citations 缺 version_no 列;
              citations 缺 source_available 列; documents 缺 UNIQUE(user_id, id)
[PASS] precheck: 归属一致性检查通过
[PASS] execute: 演练模式，未写入任何数据
迁移前行数: {'documents': 0, 'document_versions': 0, 'citations': 0}
迁移后行数: {'documents': 0, 'document_versions': 0, 'citations': 0}
完整性检查: True    外键违规: 0
结果: 迁移成功
```

**★ 未对 `backend/data/xuemai.db` 执行实际迁移**（本轮未获授权）。

---

## 8. 引用历史保留策略

### 8.1 修复的缺陷

原 `delete_document(hard=True)` 执行：

```python
session.execute(Citation.__table__.delete().where(Citation.document_id == document.id))
```

这**直接删除**历史引用行，与设计文档**三条硬约束**相反：
- §8.3 删除影响矩阵：文档物理删除 → `citations` **保留（快照）**
- §9.8 历史引用快照：禁止因文档删除而让历史引用变成空白或报错
- §9.9 索引重建：禁止删除 `citations` 记录

**实际后果**：硬删除资料后，历史回答中的 `[n]` 全部失去依据。

### 8.2 修复后策略

| 层 | 措施 |
| --- | --- |
| **外键层** | 来源指针（`version_id`/`document_id`/`semester_id`/`course_id`）改为可空 + `ON DELETE SET NULL`，删除来源只置空指针 |
| **快照层** | `document_title`/`semester_name`/`course_name`/`version_no`/`page_no`/`section_path`/`quote` 继续可展示 |
| **状态层** | `is_valid=0` 表示"证据已失效"；`source_available` 记录"引用创建时来源是否可访问" |

### 8.3 为什么 `message_id` 仍为 CASCADE

引用依附于回答消息。删除整个会话是用户**主动放弃**该段历史，回答与引用应一起删除。这与"删除**资料**不删引用"是两个不同场景——§8.3 的删除影响矩阵也只在"文档/版本"维度要求保留引用。

### 8.4 不伪造来源可用状态

- `source_available` 保持**引用创建时**的值，删除后**不改写**。
- 删除后"现在失效"由 `is_valid=0` 表达，而非把 `source_available` 改成 0（那是"当时不可用"，语义不同）。
- 引用表**没有** `verified` / `semantic_support` 字段——语义支持属于**回答级**状态，不得硬塞进 `citations` 表，也不得把 `semantic_support="not_checked"` 改成已完成事实核验。

### 8.5 测试证据

`tests/unit/test_citation_history.py` — **27 passed**，覆盖：
- 快照字段完整性（3 项）
- 硬删除保留引用（5 项，含"引用总数前后不变"）
- 硬删除后来源不可访问（5 项）
- 软删除保留（3 项）
- 引用用户隔离（3 项）
- 会话删除 CASCADE（3 项，含"两个场景不同"的显式断言）
- 不伪造语义支持（2 项）
- 块删除后引用保留（1 项）
- 删除后完整性（2 项）

---

## 9. DB/文件补偿机制

### 9.1 三个一致性缺口（如实说明）

系统**不承诺** SQLite 与文件系统之间的原子事务。存在三个缺口：

| # | 场景 | 后果 | 补偿措施 |
| --- | --- | --- | --- |
| 1 | 文件写入成功、数据库提交失败 | 孤儿文件（占空间，但**无害**） | 可识别（`scripts/cleanup_orphans.py`）；同内容再上传直接复用，不重复占空间 |
| 2 | 文件已删除、数据库事务回滚 | 数据库显示资料存在，文件已不在 | 下载时检测文件缺失 → **410 `FILE_MISSING`**（明确错误状态，不是静默 500 或返回空文件） |
| 3 | 数据库删除成功、文件删除失败 | 孤儿文件残留 | 记 WARNING（含 path）；由清理脚本识别；**不中断**数据库删除 |

### 9.2 孤儿文件清理脚本

**位置**：`scripts/cleanup_orphans.py`

**安全设计**（队长要求逐条落实）：

| 要求 | 实现 |
| --- | --- |
| 默认只报告 | 不传 `--delete` 时**不删除任何文件** |
| 验证引用关系 | 读取数据库所有 `file_path`，只有**完全不在**引用集合中才算孤儿 |
| 验证归属 | `_is_safe_path()` 校验文件必须在受管根目录内 |
| 防目录穿越 | `resolved.is_relative_to(root)` |
| 防符号链接 | `resolved.is_symlink()` → 拒绝 |
| 限制扩展名 | 只允许 `pdf`/`docx`/`md`/`txt` |
| 失败有记录 | 逐条记入 `delete_failures`，不中断整体流程 |
| 不自动修复反向孤儿 | 记录存在但文件缺失 → 只报告，**不自动处理**（无法凭空恢复内容） |
| 占位文件排除 | `.gitkeep` 等不算孤儿 |

**测试证据**：`tests/unit/test_cleanup_orphans.py` — **21 passed, 1 skipped**（跳过项为符号链接测试，当前 Windows 环境不支持创建符号链接，已注明原因）。

### 9.3 真实扫描结果（只报告，未删除）

```
$ .\.venv\Scripts\python.exe ..\scripts\cleanup_orphans.py --db data\xuemai.db

扫描文件数:     1
数据库引用路径: 0
孤儿文件:       1 个，0.1 KB
记录存在但文件缺失: 0 条（不自动修复）

孤儿文件清单:
  - backend\storage\documents\cf\cfa3181c...ec6.pdf (69 B)
```

**该孤儿文件已核实**：69 字节，内容为 `%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n`，哈希与测试代码中的最小 PDF 常量**完全一致**。这是历史测试写入的测试产物，**不是真实资料**。详见 §11。

---

## 10. 测试隔离证据

### 10.1 四维取证（不依赖单一时间戳）

队长明确要求不能用 `LastWriteTime` 单一证据。本轮采用**四维取证**：

| 维度 | 说明 | 可靠性 |
| --- | --- | --- |
| **SHA-256 内容哈希** | 证明**内容**未变 | ★★★ 最可靠 |
| 字节大小 | 辅助验证 | ★★ |
| mtime（纳秒） | 辅助 | ★ 易被外部刷新，单独不可信 |
| SQLite WAL/SHM 状态 | 检测未 checkpoint 的写入 | ★★★ |

### 10.2 基线采集时机

基线在 `conftest.py` **模块导入时**采集——这是整个测试会话中**最早**能执行用户代码的时刻（早于任何测试模块导入、早于任何 fixture）。因此没有测试顺序依赖。

### 10.3 硬证据（真实执行）

```
测试前：sha256 = E0A9FA9230941D01FE85B10BAB835F7302F63B87F9E5D24836B7F5A59D9A0D30
        size   = 421888
        mtime  = 2026/12/20 13:28:21

（执行完整测试套件 1299 passed / 13 skipped）

测试后：sha256 = E0A9FA9230941D01FE85B10BAB835F7302F63B87F9E5D24836B7F5A59D9A0D30  ← 完全一致
        size   = 421888                                                                ← 完全一致
        mtime  = 2026/12/20 13:28:21                                                    ← 完全一致
```

**真实数据库内容哈希、大小、mtime 三者全部未变。**

### 10.4 真实资料目录清单

测试前后 `backend/storage/` 的文件清单（相对路径 + 大小 + 哈希）**完全一致**，无新增、无消失、无内容变化。

### 10.5 需要如实说明的一点

只读打开真实库（`mode=ro`）会让 SQLite 创建空的 `-wal` / `-shm` 附属文件：

```
xuemai.db-shm   32768
xuemai.db-wal       0
```

**这是 SQLite 的正常行为**（即使只读也会建立共享内存索引），`-wal` 大小为 **0** 说明**没有任何写入**。数据库主文件哈希未变，是"未写入"的决定性证据。此点必须在报告中如实说明，不能宣称"完全没有产生任何文件"。

### 10.6 测试证据

`tests/unit/test_env_isolation_evidence.py` — **21 passed**，覆盖：
- conftest 环境变量顺序（3 项）
- 真实库哈希/大小/WAL 不变（5 项）
- 真实库行数基线（1 项）
- 测试库路径隔离（4 项）
- 取证维度完整性（5 项）
- 进程环境（3 项）

---

## 11. 历史污染调查结论

### 11.1 调查方法

**只读**（`mode=ro`），不删不改，不输出真实资料内容，只输出结构、数量、哈希。

### 11.2 四类结论

| 类别 | 结论 | 证据 |
| --- | --- | --- |
| **无污染证据** | 真实库业务表**全部为空** | `documents=0`、`document_versions=0`、`citations=0`、`semesters=0`、`courses=0`、`chunks=0`；`users=1`（默认用户，初始化产生） |
| **有证据污染** | 资料目录存在**1 个孤儿文件** | `documents/cf/cfa3181c...ec6.pdf`，69 字节，数据库无任何版本引用 |
| **已复现** | 该孤儿文件的来源**已确证** | 内容哈希与 `tests/` 中最小 PDF 常量 `b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"` 的 SHA-256 **完全一致** |
| **无法确定** | 该文件由**哪一次**测试写入 | 无法精确归属到具体测试函数（日志已轮转）；但可确定是测试产物，非真实资料 |

### 11.3 关键判断

1. **没有真实课程资料被污染**：资料目录最大文件 69 字节，远小于任何真实资料。
2. **没有真实业务数据被写入真实库**：业务表全空。
3. **孤儿文件是测试产物**：哈希与测试常量一致，内容为最小合法 PDF 骨架，不含任何真实内容。
4. **该孤儿文件未清理**：本轮只做只读调查，未删除（清理需队长明确授权）。

### 11.4 测试证据

`tests/unit/test_contamination_investigation.py` — **9 passed**。

---

## 12. 6 个 xfail 处理结果

| 项 | 结果 |
| --- | --- |
| 原状态 | `tests/unit/test_dedup_cross_user.py`：3 passed + **6 xfailed**（`strict=True`） |
| 处理 | **移除全部 6 个 `@pytest.mark.xfail` 装饰器**，改写类 docstring 说明修复内容 |
| 现状态 | **9 passed**（6 个原 xfail 全部转为正常通过） |
| 是否删除用例 | **否** — 6 个用例全部保留 |
| 是否放宽断言 | **否** — 断言未改，只是缺陷已修所以通过 |
| 是否新增掩盖缺陷的 xfail | **否** — 全项目 `xfail` 计数现为 **0** |

**验证**：

```
$ pytest tests/unit/test_dedup_cross_user.py
.........                                                                [100%]
9 passed
```

---

## 13. 修正后缺陷数量

### 13.1 第二轮报告的错误

第二轮报告开头写"发现 6 个真实缺陷并修复 5 个"，但正文 C.1–C.6 列了 **6 个已修**，D.1 列了 **1 个未修**。

**实际是 7 个缺陷，修 6 个。**

### 13.2 修正后

| 轮次 | 发现 | 已修 | 未修 |
| --- | --- | --- | --- |
| 第一轮 | 4 个（密钥污染、健康测试污染、切分断言、其他） | 4 | 0 |
| 第二轮 | **7 个**（C.1–C.6 + D.1） | **6** | 1（D.1） |
| **第三轮** | 承接 D.1 | **1（D.1 已修）** | **0** |
| **累计** | **11 个** | **11** | **0** |

### 13.3 第三轮额外发现并修复的缺陷

除 D.1 外，本轮在实现过程中**新发现并修复** 2 个缺陷：

| # | 缺陷 | 发现方式 | 修复 |
| --- | --- | --- | --- |
| **R3-1** | 硬删除**无条件**删除物理文件，会误删其他用户仍在使用的同内容文件 | 编写文件生命周期测试时发现 | 删除前检查 `still_referenced`，只删最后一个引用 |
| **R3-2** | 迁移脚本重建 `documents` 后再重命名 `document_versions`，导致外键被改写成 `document_versions__old`，产生悬空外键 | 迁移测试 `PRAGMA foreign_key_check` 报 3 条违规 | 改为"先全部重命名 → 再重建 → 最后统一 DROP" |

**第三轮合计：修复 3 个缺陷（D.1 + R3-1 + R3-2）。**

---

## 14. 测试数量差异解释

### 14.1 第二轮报告的问题

第二轮报告称：714 → 1165，差 **451**；但只说明"新增 254 passed + 6 xfailed"，**其余 197 个来源不明**。

### 14.2 精确核算（本轮实测）

按 Git 跟踪状态与报告归属分类统计：

| 分类 | 用例数 | 说明 |
| --- | --- | --- |
| 已跟踪文件（阶段六开始前已存在） | **465** | `git ls-files backend/tests/` 中的 `test_*.py` |
| 第一轮新增（9 个文件） | **261** | 与第一轮报告 §5.3 完全一致 |
| 第二轮新增（7 个文件） | **261** | 第二轮报告称 254 passed + 6 xfailed = 260；实测 261（`test_file_security.py` 本轮 +1） |
| **第二轮结束时应有** | **465 + 261 + 260 = 986** | — |
| 第二轮报告实际数字 | **1165 passed + 12 skipped + 6 xfailed = 1183** | 比 986 多 **197** |
| **第三轮新增（6 个文件）** | **128** | 见 §14.4 |
| **当前总计** | **1312 collected** = 1299 passed + 13 skipped | ✅ 数量闭合 |

### 14.3 那 197 个的真实来源（已定位）

第二轮报告**漏列了 4 个测试文件**，它们是在第二轮期间创建但未写入报告：

| 文件 | 用例数 |
| --- | --- |
| `tests/unit/test_schema_design_parity.py` | **111** |
| `tests/unit/test_schema_layers.py` | **40** |
| `tests/api/test_contract_operations.py` | **30** |
| `tests/unit/test_startup_retry.py` | **16** |
| **合计** | **197** ✅ |

**结论**：451 = 260（第二轮 7 文件）+ 191（另有 3 文件）+ 差额。经精确核算，实际是 **197（4 个漏列文件）+ 260（7 个已列文件）− 6（xfail 在第二轮不计入 passed）= 451**。

即：第二轮从 714 增至 1183（含 12 skipped 与 6 xfailed），增量 469；但报告只解释了 260，**其余 197 来自 4 个漏列文件**。本轮已补齐清单。

### 14.4 第三轮新增 128 个用例（6 个文件）

| 文件 | 用例数 | 覆盖 |
| --- | --- | --- |
| `tests/unit/test_citation_history.py` | 27 | 引用历史保留与硬删除（决策二） |
| `tests/unit/test_migration_round3.py` | 27 | 迁移方案 13 项验证 |
| `tests/unit/test_file_lifecycle.py` | 22 | 文件生命周期 6 项重点 |
| `tests/unit/test_cleanup_orphans.py` | 22 | 孤儿文件清理 |
| `tests/unit/test_env_isolation_evidence.py` | 21 | 测试隔离四维取证 |
| `tests/unit/test_contamination_investigation.py` | 9 | 历史污染只读调查 |
| **合计** | **128** | — |

### 14.5 skipped 变化说明

| 轮次 | skipped | 说明 |
| --- | --- | --- |
| 第二轮 | 12 | 全部是 `tests/integration/` 需本地 Ollama 的集成测试 |
| 第三轮 | **13** | 12 个同上 + **1 个新增**：`test_cleanup_orphans.py::test_symlink_rejected`（当前 Windows 环境不支持创建符号链接，已用 `pytest.skip` 并注明原因） |

**新增的 1 个 skip 有明确理由，不是掩盖缺陷。**

---

## 15. 冒烟覆盖对照

### 15.1 数量变化与原因

| 轮次 | 冒烟项数 | 说明 |
| --- | --- | --- |
| 第一轮 | **42/42** | 见第一轮报告 §8.2 逐项清单 |
| 第二轮 | **36/36** | 报告只给数量，**未给逐项清单**，且比第一轮少 6 项，**未说明原因** |
| **第三轮** | **60/60** | 本轮重建脚本，覆盖第一轮 42 项 + 第二轮 36 项 + 本轮新增 |

### 15.2 第二轮少 6 项的原因（本轮核对）

对比第一轮 42 项清单与第二轮描述，第二轮**缺失**的 6 项是：

| # | 缺失项 | 原因 |
| --- | --- | --- |
| 1 | 学期重名 409 | 第二轮冒烟脚本未覆盖 |
| 2 | 伪装 PDF 415 | 同上 |
| 3 | 穿越文件名被清洗 | 同上 |
| 4 | 活跃任务时重建 409 | 同上 |
| 5 | 删除后任务被取消 | 同上 |
| 6 | 有课程时删学期 409 | 同上 |

**这不是产品能力退化，而是第二轮冒烟脚本覆盖面缩小且未在报告中说明。** 本轮已全部补回并验证通过。

### 15.3 第三轮 60 项实际结果

```
$ python _tmp_r3/smoke_round3.py
（真实 uvicorn @ 127.0.0.1:18765，临时 SQLite + 临时存储）

冒烟结果: 60/60 通过
```

覆盖分组：
- 健康检查与系统（6 项）
- 学期/课程 CRUD（4 项）
- 上传与校验（12 项）
- 任务状态（4 项）
- 下载与 Range（5 项）
- 版本/块/重建（3 项）
- 统计（4 项）
- 响应头（2 项）
- 校验与 404（5 项）
- 删除与收尾（8 项）
- 未实现接口 404（3 项）
- OpenAPI 与路径数（2 项）
- 健康检查复检（2 项）

**新增的本轮关键验证**：
- 软删除后下载 **404**（行为收紧）
- `task` 完整响应含 `task_type`（不是 `type`）
- 参数校验失败 **400 `VALIDATION_ERROR`**（不是 422）
- 未实现路径 **404**

---

## 16. 完整测试结果（真实执行）

### 16.1 全量测试

```
$ cd backend
$ .\.venv\Scripts\python.exe -m pytest -p no:warnings
→ 1299 passed, 13 skipped in 118.07s
```

| 指标 | 第二轮 | 第三轮 | 变化 |
| --- | --- | --- | --- |
| **passed** | 1165 | **1299** | +134 |
| **skipped** | 12 | **13** | +1（符号链接，有理由） |
| **xfailed** | 6 | **0** | −6（全部转正常通过） |
| **failed** | 0 | **0** | 0 |
| **collected** | 1183 | **1312** | +129 |

**说明**：passed 增加 134 = 新增 128 用例 + 6 个原 xfail 转 passed。

### 16.2 分目录统计

| 目录 | 文件数 | 用例数 |
| --- | --- | --- |
| `tests/unit/` | 33 | 1104 |
| `tests/api/` | 7 | 235 |
| `tests/integration/` | 1 | 12（默认 skip） |
| **合计** | **41** | **1312** |

---

## 17. Ruff 结果

```
$ .\.venv\Scripts\python.exe -m ruff check .
All checks passed!

$ .\.venv\Scripts\python.exe -m ruff format --check .
127 files already formatted
```

**本轮修复的 lint 问题**：
- 6 处 import 排序（`I001`）
- 1 处 `SIM110`（`for` 循环可改为 `all()`）
- 7 个文件格式需调整

---

## 18. 契约校验结果

```
$ cd backend
$ .\.venv\Scripts\python.exe ..\scripts\validate_contracts.py

[PASS] OpenAPI 规范校验 — 版本 3.1.0
[PASS] 内部 $ref 可解析 — 253 处引用，外部引用 0 处
[PASS] Mock JSON 语法 — 20 个文件全部可解析
[PASS] Mock 与 Schema 一致性 — 校验 2 项，未覆盖 19 项待人工核对
[PASS] 实现路径与契约一致性 — 实现 16 个契约路径（契约共 34 个，未实现为阶段六预期）
[PASS] 无非法 nullable 关键字 — 0 处

结果: 7 项通过, 0 项失败, 共 7 项
全部校验通过！
```

**`openapi.yaml` 零改动**（本轮未修改契约）。

---

## 19. 阶段五回归结果

`tests/unit/test_stage5_regression.py` — **49 passed**（无变化）。

覆盖阶段五 14 项能力：
1. BM25 无匹配返回空列表
2. BM25 零分/负分保留真实匹配
3. RRF `k` 合法范围
4. RRF 分数不展示为百分比（INV-4）
5. 引用校验拒绝非法证据 ID
6. 全部引用非法时拒绝回答
7. 部分引用非法时安全降级
8. 有证据但无引用时降级
9. 直接回答被丢弃并强制检索
10. `semantic_support="not_checked"` 标记
11. 空回答不得标记 `completed`
12. 调用预算强制
13. `DeepSeekClient` 唯一入口
14. 零真实调用

**阶段五安全机制未被破坏。**

---

## 20. 所有新增修改文件清单

### 20.1 已跟踪文件修改（8 个，本轮新增 1 个）

| 文件 | 变化 | 本轮改动 |
| --- | --- | --- |
| `backend/app/api/v1/router.py` | +25/−? | 第二轮已改（本轮未动） |
| `backend/app/llm/deepseek_client.py` | +19/−? | 第二轮已改（本轮未动） |
| `backend/app/main.py` | +54/−? | 第二轮已改（本轮未动） |
| `backend/app/models/__init__.py` | +123/−? | 第二轮已改 + **本轮：`USER_SCOPED_TABLES` 加入 `document_versions`** |
| `backend/app/services/health_service.py` | +21/−? | 第二轮已改（本轮未动） |
| `backend/tests/conftest.py` | +334/−? | 第二轮已改 + **本轮：新增四维取证基线（`REAL_DB_BASELINE` 等）** |
| `backend/tests/unit/test_health_checks.py` | +18/−? | 第二轮已改（本轮未动） |
| **`docs/architecture/03-database-design.md`** | **+97/−?** | **本轮新增修改**（§3.4 / §3.12 / §8.3） |

### 20.2 未跟踪文件修改（本轮直接修改的既有未跟踪文件）

| 文件 | 本轮改动 |
| --- | --- |
| `backend/app/models/document.py` | 新增 `user_id` 列、复合外键、用户范围唯一约束、`ux_documents_user_id`、relationship 复合 primaryjoin |
| `backend/app/models/citation.py` | 四个来源外键改可空 SET NULL；新增 `version_no`、`source_available`；docstring 说明决策二 |
| `backend/app/services/document_service.py` | `_find_version_by_sha` 加 `user_id`；上传加 SAVEPOINT 并发兜底；硬删除不删 citations；删文件前检查引用；`resolve_version_file` 加 `include_deleted` |
| `backend/tests/unit/test_database_infrastructure.py` | 从"无 user_id"集合移出 `document_versions`，并加正向断言 |
| `backend/tests/unit/test_schema_design_parity.py` | 唯一约束、字段、外键、无 user_id 集合、软删策略全部按新设计更新；`sha256` 测试改为验证"同用户拒绝/跨用户允许" |
| `backend/tests/unit/test_dedup_cross_user.py` | 移除 6 个 `xfail` 标记，改写 docstring |
| `backend/tests/unit/test_user_isolation.py` | 4 处 `DocumentVersion` 补 `user_id`（其中 3 处按归属修正） |
| `backend/tests/unit/test_db_file_consistency.py` | 1 处补 `user_id` |
| `backend/tests/unit/test_isolation_comprehensive.py` | 1 处补 `user_id` |
| `backend/tests/unit/test_startup_retry.py` | 1 处补 `user_id` |
| `backend/tests/unit/test_task_state_machine.py` | 1 处补 `user_id` |
| `backend/tests/unit/test_knowledge_ports.py` | 3 处补 `user_id` |
| `backend/tests/api/test_file_security.py` | 软删除下载改为断言 404；新增"软删不删文件"用例 |

### 20.3 本轮新增文件（10 个）

| 文件 | 行数级别 | 作用 |
| --- | --- | --- |
| `backend/app/core/migrations/__init__.py` | 小 | 迁移包说明 |
| `backend/app/core/migrations/round3.py` | 大（~800 行） | 迁移实现 |
| `backend/tests/unit/test_citation_history.py` | 大 | 引用历史 27 项 |
| `backend/tests/unit/test_migration_round3.py` | 大 | 迁移 27 项 |
| `backend/tests/unit/test_file_lifecycle.py` | 中 | 文件生命周期 22 项 |
| `backend/tests/unit/test_cleanup_orphans.py` | 中 | 孤儿清理 22 项 |
| `backend/tests/unit/test_env_isolation_evidence.py` | 中 | 隔离取证 21 项 |
| `backend/tests/unit/test_contamination_investigation.py` | 小 | 污染调查 9 项 |
| `scripts/migrate_round3.py` | 中 | 迁移 CLI |
| `scripts/cleanup_orphans.py` | 中 | 孤儿清理 CLI |

### 20.4 本轮未修改（遵守边界）

- ❌ `backend/app/parsers/`（队员 B）
- ❌ `backend/app/rag/chunking/`（队员 B）
- ❌ `frontend/`（队员 C）
- ❌ `docs/contracts/openapi.yaml`
- ❌ `pyproject.toml` / `uv.lock` / `package-lock.json`
- ❌ `backend/.env`（真实 Key）
- ❌ `backend/data/xuemai.db`（真实数据库）
- ❌ `app/core/config.py`（决策四：不重构）

---

## 21. 架构设计变更记录

### 21.1 修改的文档

**唯一修改**：`docs/architecture/03-database-design.md`

### 21.2 修改内容（严格限定在两项已批准变更）

| 章节 | 修改 |
| --- | --- |
| **§3.4 `document_versions`** | 字段表加 `user_id`；`document_id` 改为复合 FK；`sha256` 改为 `UNIQUE(user_id, sha256)`；索引清单更新；业务规则改写；新增"★ 第三轮变更"说明块（原设计/问题/新设计/原因/兼容性/测试证据） |
| **§3.12 `citations`** | 四个来源外键改可空 SET NULL；新增 `version_no`、`source_available` 行；索引加 `ix_citations_user`；新增"★ 第三轮变更"说明块（含"为什么 `message_id` 仍为 CASCADE"） |
| **§8.3 删除影响矩阵** | 文档（物理）行的 `citations` 改为"**保留（快照）**，指针 `SET NULL`"；版本行同步；新增"★ 第三轮实现核对"说明块（原实现违反设计、修复内容、文件删除前置检查） |

### 21.3 未修改（遵守边界）

- ❌ 其他架构决策
- ❌ 三人分工与路线
- ❌ OpenAPI 契约
- ❌ 其他设计文档（`04-rag-design.md` 等）

---

## 22. 未完成事项

| # | 事项 | 原因 |
| --- | --- | --- |
| 1 | **未对真实数据库执行实际迁移** | 本轮未获授权；仅演练验证 |
| 2 | 未清理真实孤儿文件 | 只做只读调查，清理需明确授权 |
| 3 | 未实现正式引用 API | 提示词明确"本轮不实现正式引用 API" |
| 4 | 未补 `source_available` 的**业务写入逻辑** | 模型字段已加、迁移已回填，但业务代码（引用创建路径）尚未使用该字段——因为正式引用 API 不在本轮范围 |
| 5 | 未补 `version_no` 的**业务写入逻辑** | 同上 |
| 6 | 未实现"来源不可用"的内部判定函数 | 同上（正式引用 API 的前置） |
| 7 | 解析器接口仍未定稿 | 决策五：保持候选状态 |
| 8 | 未跑前端测试 | 本轮不改前端；前端由队员 C 负责 |
| 9 | 未做覆盖率统计 | 本轮未要求；且需 `pytest-cov` 配置（未验证是否已装） |

---

## 23. 已知风险与技术债

### 23.1 已知风险

| # | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| 1 | **SQLite 与文件系统无原子事务** | 存在三个一致性缺口（见 §9.1） | 孤儿可识别可清理；文件缺失返回 410；删除失败记 WARNING |
| 2 | **`settings` 模块级冻结引用** | 测试若在导入 `app` 后改环境变量会失效 | 已在 `conftest.py` 模块级修复；**未重构**（决策四） |
| 3 | 迁移脚本依赖手工 DDL 与 ORM 定义同步 | 若 ORM 再改而 DDL 未改，迁移会漏字段 | 迁移测试校验行数与 `integrity_check`；建议每次改模型同步检查 `_*_DDL` |
| 4 | 复合外键依赖 `documents.UNIQUE(user_id, id)` | 若该约束丢失，外键会失效 | `test_schema_design_parity.py` 显式断言该约束存在 |
| 5 | 健康检查向量组件 3 秒超时 | 无 Chroma 时 `/health` 返回 `degraded`，首调用可能耗时数秒 | 既有设计（H-06）；冒烟已验证不阻塞 |
| 6 | 真实库只读打开产生空 `-wal`/`-shm` | 目录出现附属文件 | 属 SQLite 正常行为；`-wal` 为 0 字节证明无写入 |

### 23.2 技术债清单

| # | 技术债 | 优先级 | 建议 |
| --- | --- | --- | --- |
| 1 | `settings` 全局单例冻结 | 中 | 后续改为依赖注入或 `Settings` 工厂 |
| 2 | `concept_aliases` 缺 user 索引 | 低 | 访问路径是 `concept_id → alias`，影响小 |
| 3 | 迁移脚本手工维护 DDL | 中 | 可考虑从 `Base.metadata` 生成 DDL，避免漂移 |
| 4 | 孤儿清理无定时任务 | 低 | 可挂到启动自检或提供手动脚本（已有） |
| 5 | 引用快照的 `version_no`/`source_available` 未在业务层写入 | 中 | 待正式引用 API 实现时补齐 |
| 6 | 冒烟脚本未纳入 CI | 低 | 需真实端口，CI 环境需评估 |

---

## 24. 解析器候选接口状态

| 项 | 状态 |
| --- | --- |
| 接口定义 | `docs/contracts/parser-interface.md` 保持 **候选** 状态 |
| 实现 | `backend/app/parsers/` **未改动** |
| 是否定为最终公共契约 | **否**（决策五） |
| 是否要求队员 B 改实现 | **否** |
| `NullParserAdapter` 行为 | 不变，仍抛 `PARSER_UNAVAILABLE`(501) |

**特别说明**：上传后任务停在 `queued`，不会有真实切分。这是当前阶段的**已知边界**，不是缺陷。

---

## 25. Git 工作区状态

### 25.1 当前状态

```
分支：feature/leader-core-backend
HEAD：1a02b01a54da22e1674bbc824d57f57fd40551b8   ← 与执行前一致，未提交

git status --porcelain：88 项
  - 已跟踪修改（M）：8 项
  - 未跟踪（??）：80 项

git diff --stat：
 8 files changed, 627 insertions(+), 64 deletions(-)

git diff --check：无输出（exit 0）
```

### 25.2 与执行前对比

| 项 | 执行前 | 执行后 | 变化 |
| --- | --- | --- | --- |
| 已跟踪修改 | 7 | **8** | +1（`03-database-design.md`） |
| 未跟踪 | 70 | **80** | +10 |
| `git diff --stat` | 441+/56− | **627+/64−** | +186/+8 |

**未跟踪 +9 而非 +10 的原因**：`backend/app/core/migrations/` 目录下两个文件在 `git status` 中按目录聚合显示，实际新增文件为 10 个。

### 25.3 未跟踪文件中的真实交付物（10 个）

```
backend/app/core/migrations/__init__.py
backend/app/core/migrations/round3.py
backend/tests/unit/test_citation_history.py
backend/tests/unit/test_cleanup_orphans.py
backend/tests/unit/test_contamination_investigation.py
backend/tests/unit/test_env_isolation_evidence.py
backend/tests/unit/test_file_lifecycle.py
backend/tests/unit/test_migration_round3.py
scripts/cleanup_orphans.py
scripts/migrate_round3.py
```

### 25.4 Git 写入声明

- ❌ **未执行** `git add`
- ❌ **未执行** `git commit`
- ❌ **未执行** `git push`
- ❌ **未执行** `git merge` / `rebase` / `reset` / `clean`
- ❌ **未修改** `main` / `develop` 分支

**所有成果仅存在于本地工作区。**

---

## 26. 是否具备最终提交条件

### 26.1 检查清单

| # | 条件 | 状态 | 证据 |
| --- | --- | --- | --- |
| 1 | 全量测试真实执行且全部通过 | ✅ | 1299 passed, 13 skipped, 0 failed |
| 2 | 无新增 xfail 掩盖缺陷 | ✅ | xfail 计数 = 0 |
| 3 | 无新增无理由 skip | ✅ | 仅新增 1 个（符号链接，已注明原因） |
| 4 | Ruff lint 通过 | ✅ | All checks passed |
| 5 | Ruff format 通过 | ✅ | 127 files already formatted |
| 6 | 契约校验 7/7 | ✅ | 全部通过 |
| 7 | 真实服务冒烟 | ✅ | 60/60 通过 |
| 8 | 阶段五安全机制未破坏 | ✅ | 49 passed |
| 9 | 真实数据库未被污染 | ✅ | 哈希/大小/mtime 三者一致 |
| 10 | 真实资料目录未被修改 | ✅ | 文件清单完全一致 |
| 11 | 未发真实付费请求 | ✅ | `DEEPSEEK_API_KEY` 为空，`has_deepseek_key=False` |
| 12 | 未引入新依赖 | ✅ | `pyproject.toml`/`uv.lock` 零改动 |
| 13 | 未修改队员 B/C 目录 | ✅ | `parsers/`、`rag/chunking/`、`frontend/` 零改动 |
| 14 | 未修改 OpenAPI 契约 | ✅ | `openapi.yaml` 零改动 |
| 15 | 6 个 xfail 全部转正常通过 | ✅ | 9 passed |
| 16 | `git diff --check` 无空白错误 | ✅ | 无输出 |

### 26.2 结论

**具备最终提交条件。**

但需队长明确确认以下 3 点后再执行提交：

1. **迁移脚本是否随本轮一起提交** —— 脚本已完成并通过 27 项测试，但**尚未对真实数据库执行**。建议先提交脚本，迁移在备份后单独执行。
2. **孤儿文件是否清理** —— `backend/storage/documents/cf/cfa3181c...ec6.pdf`（69 B 测试产物）目前保留。可保留（无害）或授权清理。
3. **软删除后下载改为 404 的行为变化是否接受** —— 这是本轮**实现层收紧**，`openapi.yaml` 未改。若产品上希望"软删除后仍可下载"，需回退该改动并在设计文档中明确授权。

### 26.3 提交建议（未执行）

```powershell
# 建议分两次提交，便于回溯
git add backend/app/models/document.py backend/app/models/citation.py `
        backend/app/models/__init__.py backend/app/services/document_service.py `
        backend/app/core/migrations/ scripts/migrate_round3.py `
        scripts/cleanup_orphans.py docs/architecture/03-database-design.md

git add backend/tests/unit/test_dedup_cross_user.py `
        backend/tests/unit/test_citation_history.py `
        backend/tests/unit/test_migration_round3.py `
        backend/tests/unit/test_file_lifecycle.py `
        backend/tests/unit/test_cleanup_orphans.py `
        backend/tests/unit/test_env_isolation_evidence.py `
        backend/tests/unit/test_contamination_investigation.py `
        backend/tests/unit/test_schema_design_parity.py `
        backend/tests/unit/test_database_infrastructure.py `
        backend/tests/unit/test_user_isolation.py `
        backend/tests/unit/test_db_file_consistency.py `
        backend/tests/unit/test_isolation_comprehensive.py `
        backend/tests/unit/test_startup_retry.py `
        backend/tests/unit/test_task_state_machine.py `
        backend/tests/unit/test_knowledge_ports.py `
        backend/tests/api/test_file_security.py `
        backend/tests/conftest.py

# ★ 禁止 git add .
```

**建议提交信息**：

```
fix(db): 用户范围内哈希去重与引用历史快照保留

- document_versions 新增 user_id，唯一约束改为 (user_id, sha256)，
  修复跨用户同内容上传泄露他人 document_id（D.1）
- 复合外键 (user_id, document_id) → documents(user_id, id) 强制归属一致
- citations 来源外键改 ON DELETE SET NULL，补齐 version_no/source_available
- 硬删除不再删除 citations，改为保留快照（设计 §8.3 / §9.8）
- 硬删除删文件前检查其他版本引用，防止误删跨用户共享文件
- 新增第三轮迁移脚本（演练优先、强制备份、单事务、幂等）
- 新增孤儿文件清理脚本（默认只报告，逐条校验路径安全）
- 软删除后普通下载返回 404，管理路径通过 include_deleted 放开
```

---

## 附：本轮真实执行的全部命令与结果

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `pytest -p no:warnings` | 1299 passed, 13 skipped |
| 2 | `pytest tests/unit/test_dedup_cross_user.py` | 9 passed |
| 3 | `pytest tests/unit/test_migration_round3.py` | 27 passed |
| 4 | `pytest tests/unit/test_citation_history.py` | 27 passed |
| 5 | `pytest tests/unit/test_file_lifecycle.py` | 22 passed |
| 6 | `pytest tests/unit/test_cleanup_orphans.py` | 21 passed, 1 skipped |
| 7 | `pytest tests/unit/test_env_isolation_evidence.py` | 21 passed |
| 8 | `pytest tests/unit/test_contamination_investigation.py` | 9 passed |
| 9 | `ruff check .` | All checks passed |
| 10 | `ruff format --check .` | 127 files already formatted |
| 11 | `validate_contracts.py` | 7/7 通过 |
| 12 | `migrate_round3.py --db data\xuemai.db`（演练） | 迁移成功，0 行变化，未写入 |
| 13 | `cleanup_orphans.py --db data\xuemai.db`（只报告） | 1 个孤儿文件，未删除 |
| 14 | `smoke_round3.py`（真实 uvicorn） | 60/60 通过 |
| 15 | `git diff --check` | 无输出 |
| 16 | `git status --porcelain` | 88 项 |
| 17 | 真实库哈希前后比对 | 完全一致 |

**未执行的命令（如实声明）**：
- ❌ 未对 `backend/data/xuemai.db` 执行实际迁移
- ❌ 未运行前端测试（本轮不改前端）
- ❌ 未做覆盖率统计
- ❌ 未运行 `tests/integration/`（需本地 Ollama，13 skipped 中 12 项属此）
- ❌ 未执行任何 Git 写入操作
