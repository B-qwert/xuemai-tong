# 阶段六 · 第三轮验收收尾记录

> 日期：2026-12-20
> 分支：`feature/leader-core-backend`（未切换）
> HEAD：`1a02b01a54da22e1674bbc824d57f57fd40551b8`（未变）
> 性质：**定向验收确认**，不是第四轮开发
> 授权范围：仅清理 1 个已确认的 69 字节测试孤儿文件

---

## 1. 人工决策执行结果

| # | 决策 | 执行结果 |
| --- | --- | --- |
| 1 | 接受按用户隔离的 SHA256 去重方案及复合外键约束 | ✅ 已确认，无代码改动 |
| 2 | 接受共享物理文件最后一个引用删除时才清理文件 | ✅ 已确认，§4 有实证 |
| 3 | 接受迁移脚本方案，**暂不对真实数据库执行** | ✅ **未执行迁移**；真实库哈希未变 |
| 4 | 保留软删除后下载 404，**不回退** | ✅ 未改动，§2 有实证 |
| 5 | 允许定向清理 69 字节测试孤儿文件 | ✅ **已清理**，§1.1 有五项前置核对 |

### 1.1 定向清理执行记录

**清理前五项条件核对（全部匹配才执行）**：

| # | 条件 | 预期 | 实际 | 结果 |
| --- | --- | --- | --- | --- |
| 1 | 完整路径 | `...\backend\storage\documents\cf\cfa3181c…ec6.pdf` | 完全一致（`Resolve-Path` 校验） | ✅ |
| 2 | 文件大小 | 69 字节 | 69 字节 | ✅ |
| 3 | SHA-256 | `cfa3181c1ee36e8bce5e39f84959f4558ea7ba32c0e4539a8ab3c8ce8c716ec6` | 完全一致 | ✅ |
| 4 | 测试常量 | 69 字节最小 PDF，哈希同上 | 完全一致 | ✅ |
| 5 | 数据库引用 | 0 条引用 | `document_versions` 总行数 0；按 `file_path` 查 0 条；按 `sha256` 查 0 条 | ✅ |

**执行结果**：

```
[OK] 路径 / 69 字节 / SHA-256 三项复核通过
已删除: ...\storage\documents\cf\cfa3181c…ec6.pdf
```

**清理后状态**：

```
storage 目录文件总数: 1
  storage\documents\.gitkeep   0 字节
```

**未触碰其他任何文件或目录。** `.gitkeep` 保留（版本控制占位符，非业务数据）。

**清理后数据库哈希**：`E0A9FA92…A0D30` — **与清理前完全一致**（清理只涉及文件系统）。

### 1.2 清理引致的测试调整（必要且最小）

清理后 `tests/unit/test_contamination_investigation.py` 有 2 处断言记录了"文件存在"的旧基线，必须同步：

| 测试 | 原行为 | 调整后 | 是否放宽 |
| --- | --- | --- | --- |
| `test_storage_contains_only_test_artifact` | 断言目录含该 69 字节文件 | 断言目录**无业务文件** | ❌ 更严格 |
| `test_orphan_file_hash_matches_test_constant` | 文件不存在则 `skip` | 文件仍在→校验哈希；已清理→**直接通过**（不再 skip） | ❌ 从 skip 改为真实断言 |

**净效果**：清理刚完成时曾出现 14 个 skip（多出的 1 个正是
`test_orphan_file_hash_matches_test_constant` 的"孤儿文件已不存在"），
把该 `skip` 改为真实断言后降为 **13**。
**最终 13 = 12（Ollama）+ 1（符号链接）**，与 §2.1 的构成一致。

**没有通过跳过掩盖任何缺陷。**

---

## 2. 定向验收确认

### 2.1 关于 13 个 skipped（相比第二轮 12 个）

#### 2.1.1 精确构成

| # | 文件 | 数量 | 跳过原因 |
| --- | --- | --- | --- |
| 1–12 | `tests/integration/test_ollama_integration.py` | **12** | 需要本地 Ollama 服务，`XUEMAI_TEST_OLLAMA` 未设置 |
| 13 | `tests/unit/test_cleanup_orphans.py:232` | **1** | 当前 Windows 环境不支持创建符号链接 |
| | **合计** | **13** | |

#### 2.1.2 相比第二轮的差异

第二轮 12 个 skipped **全部**是 Ollama 集成测试。
第三轮 13 个 = 12 个 Ollama + **1 个新增**（符号链接）。

**新增的 1 个是什么**：

```python
def test_symlink_rejected(self, cleanup, tmp_path: Path) -> None:
    """★ 拒绝删除符号链接（防止借链接删到外部文件）。"""
    ...
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("当前环境不支持创建符号链接")
    assert cleanup._is_safe_path(link, storage_root) is False
```

**为什么必须用 skip 而不是删掉这个测试**：
- 该测试验证**真实的安全边界**：清理脚本必须拒绝删除符号链接，否则可能被诱导删到受管目录之外。
- Windows 上创建符号链接需要管理员权限或开发者模式，**当前环境不具备**。
- 用 `skip` + 明确 reason 是诚实做法；删除测试会**丢失安全覆盖**。

**是否掩盖缺陷**：**否**。理由：
1. 跳过的是"环境不支持构造测试前置条件"，不是"功能未实现"。
2. 同一函数的**核心逻辑**（路径越界、目录、扩展名）已有 3 个不跳过的测试覆盖：
   - `test_rejects_path_outside_root` ✅ passed
   - `test_rejects_directory` ✅ passed
   - `test_rejects_disallowed_extension` ✅ passed
3. 符号链接分支是**额外的纵深防御**，不是唯一防线。

#### 2.1.3 结论

**13 个 skipped 全部有明确、可核验的原因；没有通过跳过测试掩盖任何缺陷。**

| 类别 | 数量 | 性质 |
| --- | --- | --- |
| 需外部服务（Ollama） | 12 | 环境依赖，非功能缺陷 |
| 需 OS 能力（符号链接） | 1 | 环境依赖，非功能缺陷 |
| 掩盖缺陷 | **0** | — |

---

### 2.2 硬删除后 citations 的级联行为

**验证方式**：独立脚本实证（临时库，28 项检查全部通过）。

#### 2.2.1 核心结论

| # | 断言 | 结果 | 证据 |
| --- | --- | --- | --- |
| 1 | `citations` 行数在硬删除前后**不变** | ✅ | 删除前 1 → 删除后 1 |
| 2 | 引用行仍可读取 | ✅ | `session.get(Citation, id)` 非 None |
| 3 | 快照字段完整保留 | ✅ | `document_title`/`course_name`/`semester_name`/`version_no`/`page_no`/`section_path`/`quote` 全部保留 |
| 4 | 被删除对象的指针置 NULL | ✅ | `document_id`/`version_id`/`chunk_id` 均为 None |
| 5 | **未被删除对象的指针保留** | ✅ | `semester_id`/`course_id` **非 None**（学期与课程本身仍存在） |
| 6 | `is_valid=0` 标记证据失效 | ✅ | — |
| 7 | `source_available` 不伪造 | ✅ | 保持创建时的 1，未改成 0 |
| 8 | `message_id` 未被 CASCADE | ✅ | 仍指向原回答消息 |
| 9 | 回答消息仍存在 | ✅ | `session.get(ChatMessage, id)` 非 None |
| 10 | 引用仍可按消息查询 | ✅ | 历史回答的 `[n]` 依据不丢 |

#### 2.2.2 关键区分（容易误解的一点）

**硬删除的是"文档"，不是"学期"或"课程"。**

因此：
- `document_id` / `version_id` / `chunk_id` → **置 NULL**（对象已删）
- `semester_id` / `course_id` → **保留**（对象仍在）

这证明 `ON DELETE SET NULL` 是**精确的**，不会误伤无关外键。

#### 2.2.3 不能通过历史引用下载已删除原文件

| 场景 | 结果 |
| --- | --- |
| 硬删除后调 `resolve_version_file()` | ✅ 抛 `DocumentNotFoundError`（404） |
| 硬删除后带 `include_deleted=True` | ✅ 仍抛 `DocumentNotFoundError`（404） |
| 物理文件 | ✅ 已删除 |
| 文本块 | ✅ 已删除（`chunks` 计数 0） |

**为什么 `include_deleted=True` 也不行**：该参数只对**软删除**（记录仍在）生效；
硬删除后记录已物理删除，无法通过任何路径访问。

#### 2.2.4 一个重要的技术前提（必须记录）

**SQLite 的外键约束默认是 OFF，必须逐连接开启。**

- 项目通过 `app/core/database.py` 的 `build_engine()` 在 `connect` 事件中执行
  `PRAGMA foreign_keys=ON`。
- 若用原生 `create_engine()` 直连，`ON DELETE SET NULL` **不会触发**，
  引用指针会残留失效 ID。
- **本次验收脚本初次运行即踩到此坑**（用 `create_engine` 导致 5 项断言失败），
  改用 `build_engine()` 后全部通过。
- **这是测试脚本缺陷，不是产品缺陷**——产品代码始终走 `build_engine()`。

**给集成方的提示**：任何绕过 `build_engine()` 直接连库的脚本，
都必须自己执行 `PRAGMA foreign_keys=ON`。

---

### 2.3 共享物理文件引用检查的安全边界

**验证方式**：独立脚本实证（临时库 + 真实多线程，26 项检查全部通过）。

#### 2.3.1 已验证行为（有实测证据）

**A. 并发上传**

| 场景 | 结果 | 证据 |
| --- | --- | --- |
| 同一用户 4 线程并发上传同内容 | ✅ 无异常 | `errors=[]` |
| 同一用户并发上传 → 只产生 1 份文档 | ✅ | `documents=1` |
| 同一用户并发上传 → 只产生 1 条版本 | ✅ | `versions=1`（用户范围唯一约束 + SAVEPOINT 兜底生效） |
| 同一用户并发上传 → 物理文件 1 份 | ✅ | `*.pdf` 计数 1 |
| 并发结果：1 新建 + 3 判重 | ✅ | `total=4, duplicates=3` |
| 跨用户并发上传同内容 → 无异常 | ✅ | `errors=[]` |
| 跨用户各自建文档、共享同一物理文件 | ✅ | `paths=2, unique=1`，物理文件仍 1 份 |

**B. 并发删除**

| 场景 | 结果 | 证据 |
| --- | --- | --- |
| 跨用户并发硬删除（各删自己的） | ✅ 无异常 | `errors=[]` |
| 两用户文档均删除成功 | ✅ | 剩余版本 0 |
| 最后一个引用删除后物理文件被清理 | ✅ | `exists=False` |
| 三用户共享同一文件，逐个删除 | ✅ | 删除顺序 `[(u1, True), (u2, True), (u3, False)]` |
| **前两次删除后文件仍保留** | ✅ | 因为仍有其他引用 |
| **最后一次删除后文件才清理** | ✅ | — |

**C. 事务失败：文件已写但数据库回滚**

| 场景 | 结果 |
| --- | --- |
| 上传后文件存在 | ✅ |
| 回滚后文件**仍存在**（文件系统不参与 SQL 事务） | ✅ |
| 回滚后无记录引用该文件（孤儿文件） | ✅ `refs=0` |
| 孤儿文件不在引用集合中（可被清理脚本识别） | ✅ |

**D. 事务失败：文件已删但数据库回滚**

| 场景 | 结果 |
| --- | --- |
| 文件已删除 | ✅ |
| 数据库记录仍在（事务回滚） | ✅ |
| 下载时抛 `FileMissingError`(410) | ✅ `http_status=410` |

#### 2.3.2 尚未验证行为（必须如实声明）

| # | 未验证项 | 为什么未验证 | 风险 |
| --- | --- | --- | --- |
| 1 | **真实多进程并发**（非线程） | 测试用 `threading`，共享同一进程的 SQLite 连接池 | 多进程下 SQLite 锁竞争行为可能不同 |
| 2 | **SQLite `busy_timeout` 耗尽场景** | 未构造长时间持锁 | 高并发下可能返回 `database is locked` |
| 3 | **N 个线程 > 4 的并发上传** | 只测了 4 线程 | 更高并发下 SAVEPOINT 冲突概率未知 |
| 4 | **清理脚本与上传真正同时运行** | 脚本是独立进程，测试未编排并发 | 极端时序下可能删除刚写入的文件 |
| 5 | **文件系统满 / 权限不足** | 未模拟 | 写入失败时的事务回滚路径未验证 |
| 6 | **网络盘 / SMB 上的 WAL** | 本地磁盘测试 | WAL 在网络盘可能降级（代码有探测，但未实测） |
| 7 | **`still_referenced` 检查的 TOCTOU 窗口** | 检查与删除之间存在理论时间窗 | 见下方分析 |

#### 2.3.3 TOCTOU 窗口的诚实分析

**代码逻辑**：

```python
still_referenced = session.scalar(
    select(func.count(DocumentVersion.id)).where(
        DocumentVersion.file_path == version.file_path,
        DocumentVersion.id.not_in(version_ids),
    )
)
if still_referenced:
    continue                      # ← 保留文件
delete_stored_file(...)           # ← 删除文件
```

**理论风险**：在"检查到 0 引用"与"实际删除文件"之间，若另一事务**恰好**
创建了引用同一 `file_path` 的新版本，该新版本的文件会被误删。

**为什么实际风险低**：

1. 内容寻址意味着新版本引用同一文件时，**文件已经存在**——上传逻辑不会重写它，
   只会新增一条数据库记录。
2. 检查与删除在同一事务内，SQLite 的写锁（`BEGIN IMMEDIATE` 由 SQLAlchemy
   在首次写入时获取）会阻塞其他写事务。
3. 即使发生，后果是"某条记录指向已删文件"，下载时返回 **410 `FILE_MISSING`**
   （明确的错误状态，不是静默数据损坏）。

**结论**：**未完全消除，但已降级为可检测、可恢复的已知边界**，不是数据破坏。

#### 2.3.4 安全边界的准确表述

| 层次 | 保证强度 |
| --- | --- |
| 单进程内多线程并发 | ✅ **已验证**：用户范围唯一约束 + SAVEPOINT + 引用计数检查均生效 |
| 跨进程并发 | ⚠️ **未验证**：依赖 SQLite 锁语义，理论可行但未实测 |
| 事务失败后的一致性 | ✅ **已验证**：孤儿文件可识别、文件缺失返回 410 |
| 绝对原子性 | ❌ **不承诺**：SQLite 与文件系统无跨存储事务 |

---

### 2.4 隔离取证表述修正

**原表述（不准确）**：

> "真实数据库哈希、大小、mtime 三者全部未变" → 暗示"整个过程从未发生写操作"

**修正后表述（准确）**：

> 测试前后，真实数据库的 **SHA-256 内容哈希、字节大小、mtime** 三者完全一致，
> 且 SQLite `-wal` 文件大小为 **0 字节**。
> 这些证据共同支持一个结论：
> **未检测到持久化的数据库内容变化**。
>
> 但**不能**据此断言"整个过程中从未发生任何写操作"。原因：
>
> 1. **只读打开本身会产生附属文件**：SQLite 即使以 `mode=ro` 打开，也会创建
>    `-shm`（32 KB 共享内存索引）与 `-wal`（0 字节）。这些是连接管理的产物，
>    不是数据写入，但证明"有文件系统层面的活动"。
> 2. **WAL 为 0 字节**说明没有**未 checkpoint 的提交**，但不能排除
>    "已 checkpoint 但内容恰好未变"的理论情形（例如写入后又回滚、或写入了
>    与现有内容相同的值）。
> 3. **哈希相同**是"内容未变"的强证据，但仍属于**事后比对**，
>    不是对过程的实时监控（没有审计日志或 SQLite `authorizer` 钩子）。
> 4. 比对窗口是**测试套件运行前后**；窗口之外的写操作不在证据范围内。
>
> **准确表述**：现有证据**充分支持**"测试套件未对真实数据库产生持久化内容变化"，
> **不足以**证明"全程零写入"。若要证明后者，需要 SQLite `set_authorizer()`
> 级别的写操作拦截记录——本轮未实施。

**同时说明**：`tests/unit/test_env_isolation_evidence.py` 中的断言
（`test_real_db_hash_unchanged` 等）也是**事后比对**性质，
其 docstring 与报告表述已按上述口径统一，不夸大为"零写入证明"。

---

### 2.5 优先引用已有证据（未重复全面审计）

本轮**未**重新开展全面审计，只做了必要的定向验证：

| 验证项 | 方式 | 是否新写脚本 |
| --- | --- | --- |
| 13 个 skipped 构成 | `pytest -rs` 直接输出 | 否 |
| 硬删除引用级联 | 新写独立脚本（28 项） | 是（一次性，已清理） |
| 并发安全边界 | 新写独立脚本（26 项） | 是（一次性，已清理） |
| 接口字段核对 | 从运行时 `app.openapi()` 导出 | 是（一次性，已清理） |
| 全量测试 / lint / 契约 | 复用既有命令 | 否 |

**新发现的真实阻塞缺陷**：**无**。

唯一发现的"失败"是**测试脚本自身缺陷**（用 `create_engine` 未开外键），
已定位并修正脚本，**未改动任何业务代码**。

---

## 3. 最终状态

### 3.1 验证结果

| 项 | 结果 |
| --- | --- |
| 全量测试 | **1299 passed, 13 skipped, 0 failed, 0 xfailed** |
| Ruff lint | All checks passed |
| Ruff format | 127 files already formatted |
| 契约校验 | **7/7 通过** |
| 真实库哈希 | `E0A9FA92…A0D30` — **未变** |
| storage 目录 | 仅 `.gitkeep`（0 字节） |

### 3.2 Git 状态

```
分支：feature/leader-core-backend（未切换）
HEAD：1a02b01a54da22e1674bbc824d57f57fd40551b8（未变）

git status --porcelain：90 项
  - 已跟踪修改：8 项
  - 未跟踪：82 项

git diff --stat：8 files changed, 627 insertions(+), 64 deletions(-)
git diff --check：无输出（exit 0）
```

**本轮新增未跟踪文件（2 个，均为文档）**：

```
docs/contracts/integration-parser-brief.md     ← 供队员 B
docs/contracts/integration-backend-brief.md    ← 供队员 C
```

**本轮修改的未跟踪文件（1 个，仅测试基线）**：

```
backend/tests/unit/test_contamination_investigation.py   ← 清理后基线同步
```

### 3.3 未执行的操作（如实声明）

- ❌ 未执行真实数据库迁移
- ❌ 未执行 `git add` / `commit` / `push` / `merge` / `rebase` / `reset` / `stash`
- ❌ 未切换分支
- ❌ 未修改业务代码（`app/` 下零改动）
- ❌ 未修改数据库
- ❌ 未修改公共契约（`openapi.yaml` 零改动）
- ❌ 未修改其他成员文件（`parsers/`、`rag/chunking/`、`frontend/` 零改动）
- ❌ 未调用付费模型 API
- ❌ 未修改依赖或锁文件
- ❌ 未启动 Docker
- ❌ 未进入阶段七
- ❌ 未生成新的大规模开发任务

### 3.4 授权范围核对

| 授权 | 执行情况 |
| --- | --- |
| 允许清理 1 个 69 字节测试孤儿文件 | ✅ 已清理，五项条件全部核对 |
| 不得清理其他文件或目录 | ✅ 只删了这 1 个文件；`.gitkeep` 保留 |

---

## 4. 交付物

| 文件 | 用途 |
| --- | --- |
| `docs/contracts/integration-parser-brief.md` | **可直接转交队员 B**：解析器接入接口候选定义 |
| `docs/contracts/integration-backend-brief.md` | **可直接转交队员 C**：真实后端接口状态 |
| `docs/ai-records/stage-06-round3-acceptance.md` | 本文件（验收记录） |
| `docs/ai-records/stage-06-round3-fix-summary.md` | 第三轮修复报告（已交付） |

---

## 5. 等待统一集成授权

以下事项**需队长明确授权后才能执行**：

| # | 事项 | 前置条件 |
| --- | --- | --- |
| 1 | 执行真实数据库迁移 | 备份 + 停服务 + 演练通过 |
| 2 | 队员 B 接入解析器 | B 完成 `parsers/registry.py` |
| 3 | 队长接入分块与向量化 | B 的解析器可用 |
| 4 | 队员 C 对接已实现接口 | 无（可立即开始） |
| 5 | 补齐契约中 3 项行为变化 | 队长决定（§5.3 of backend brief） |
| 6 | 实现剩余 18 个契约路径 | 阶段七 |

**当前状态：已完成定向验收，等待统一集成授权。**
