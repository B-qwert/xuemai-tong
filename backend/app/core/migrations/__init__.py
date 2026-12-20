"""数据库迁移脚本包。

★ 为什么手写而不是 Alembic：
  `AGENTS.md` §2.1 明确禁止 Alembic（MVP 用 `create_all` + 手写迁移脚本）。

★ 已包含的迁移：
  - `round3`：`document_versions` 用户范围内哈希去重 +
    `citations` 来源外键改 SET NULL 并补快照字段。

★ 使用方式（**真实数据库迁移前必须备份**）：

```powershell
# 1. 演练（只检测，不写入）
python -m app.core.migrations.round3 --db backend/data/xuemai.db --dry-run

# 2. 正式迁移（强制备份）
python -m app.core.migrations.round3 --db backend/data/xuemai.db `
    --backup-dir backend/data/backups
```

★ 安全保证：
  - 默认演练模式。
  - 归属无法确定时**停止**，不猜测、不丢弃。
  - 单事务执行，失败自动回滚。
  - 前后校验行数、`foreign_key_check`、`integrity_check`。
  - 幂等：已迁移的库会跳过。
"""

from app.core.migrations import round3

__all__ = ["round3"]
