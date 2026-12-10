"""Small server-enforced permission map for the four administrative roles."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException

from app.dependencies import require_user
from app.models import User

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": frozenset(
        {
            "dashboard",
            "catalog",
            "media",
            "inventory",
            "orders",
            "customers",
            "reviews",
            "content",
            "settings",
            "staff",
            "audit",
            "backups",
            "imports",
        }
    ),
    "admin": frozenset(
        {
            "dashboard",
            "catalog",
            "media",
            "inventory",
            "orders",
            "customers",
            "reviews",
            "content",
            "settings",
            "imports",
        }
    ),
    "catalog_manager": frozenset(
        {"dashboard", "catalog", "media", "inventory", "content", "imports"}
    ),
    "order_manager": frozenset({"dashboard", "inventory", "orders", "customers", "reviews"}),
}


def has_permission(user: User | None, permission: str) -> bool:
    return bool(
        user
        and user.is_active
        and user.role == "admin"
        and permission in ROLE_PERMISSIONS.get(user.admin_role or "admin", frozenset())
    )


def ensure_permission(user: User | None, permission: str) -> None:
    if not has_permission(user, permission):
        raise HTTPException(status_code=403, detail="Недостаточно прав для этого действия")


def require_permission(permission: str) -> Callable:
    def dependency(user: Annotated[User, Depends(require_user)]) -> User:
        ensure_permission(user, permission)
        return user

    return dependency
