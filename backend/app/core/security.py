"""当前用户与数据归属（本地单用户模式，P0）。

设计依据 `docs/architecture/03-database-design.md` §16，特别是 §16.4.1 与 §16.6.1：

★ 核心原则（不可妥协）：
   1. **`user_id` 只能来自服务端**。`get_current_user()` 是唯一身份入口，
      **禁止**从请求体、query 参数、header、cookie 或前端 localStorage 读取 `user_id`。
   2. **每个业务查询都必须带 `user_id` 过滤**，包括详情、更新、删除。
      缺一个就是越权漏洞，且单用户阶段测试无法发现（数据都一样）。
   3. **跨用户访问返回 404，不是 403**（避免泄露资源存在性）。
   4. 数据库关系不得允许跨用户错误关联（service 层显式校验父资源归属）。

★ P0 → P1 迁移路径：
   只需替换 `resolve_current_user()` 的实现（改为校验 JWT），
   所有路由签名与 service 签名**保持不变**。这是本设计的核心价值。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import constants as C
from app.core.logging import get_logger
from app.models import User

logger = get_logger(__name__)


@dataclass(frozen=True)
class CurrentUser:
    """当前请求的用户身份（不可变，避免被下游意外改写）。

    Attributes:
        id: 用户 ID（服务端可信）。
        username: 登录名。
        display_name: 显示名。
    """

    id: str
    username: str
    display_name: str | None

    @classmethod
    def from_model(cls, user: User) -> CurrentUser:
        """由 ORM 用户对象构造。"""
        return cls(id=user.id, username=user.username, display_name=user.display_name)


#: P0 固定默认用户（与 `users` 表首行一致；不读数据库即可返回，避免每请求一次查询）
DEFAULT_LOCAL_USER = CurrentUser(
    id=C.DEFAULT_USER_ID,
    username=C.DEFAULT_USERNAME,
    display_name=C.DEFAULT_DISPLAY_NAME,
)


def resolve_current_user(session: Session) -> CurrentUser:
    """解析当前请求的用户（P0：固定返回默认本地用户）。

    ★ P1 替换点：改为校验 JWT 并查询用户；**不要**在这里读取客户端参数。

    Args:
        session: 数据库会话（用于确认默认用户仍存在且启用）。

    Returns:
        当前用户。

    Raises:
        RuntimeError: 默认用户缺失或被停用（数据异常，需人工介入）。
    """
    user = session.scalar(select(User).where(User.id == C.DEFAULT_USER_ID, User.is_active == 1))
    if user is None:
        msg = (
            f"默认本地用户 {C.DEFAULT_USER_ID} 不存在或已停用，"
            "请先运行数据库初始化（initialize_database）"
        )
        raise RuntimeError(msg)
    return CurrentUser.from_model(user)


def get_current_user_id(session: Session) -> str:
    """便捷函数：只取用户 ID（大多数查询只需要这个）。"""
    return resolve_current_user(session).id


__all__ = [
    "DEFAULT_LOCAL_USER",
    "CurrentUser",
    "get_current_user_id",
    "resolve_current_user",
]
