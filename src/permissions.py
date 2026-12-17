"""Role definitions and reusable authorization guards."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, ParamSpec, TypeVar

from src.entities.user import AuthenticatedUser

P = ParamSpec("P")
R = TypeVar("R")


class AuthenticationError(ValueError):
    """Raised when a user cannot be authenticated."""


class AuthenticationSetupError(RuntimeError):
    """Raised when the required authentication schema has not been installed."""


class AuthorizationError(PermissionError):
    """Raised when an authenticated user lacks a required permission."""


ROLE_LABELS: dict[str, str] = {
    "admin": "Admin",
    "hr": "HR",
    "project_manager": "Project Manager",
    "analyst": "Analyst",
}

PERMISSIONS_BY_ROLE: dict[str, frozenset[str]] = {
    "admin": frozenset(
        {
            "home.view",
            "employees.directory.read",
            "employees.profile.read",
            "employees.scd.read",
            "employees.write",
            "projects.read",
            "projects.write",
            "reviews.read",
            "reviews.submit",
            "reviews.write",
            "analytics.kpi",
            "analytics.full",
            "analytics.project",
            "analytics.scd",
            "users.manage",
        }
    ),
    "hr": frozenset(
        {
            "home.view",
            "employees.directory.read",
            "employees.profile.read",
            "employees.scd.read",
            "employees.write",
            "projects.read",
            "reviews.read",
            "analytics.kpi",
            "analytics.full",
            "analytics.project",
            "analytics.scd",
        }
    ),
    "project_manager": frozenset(
        {
            "home.view",
            "employees.directory.read",
            "projects.read",
            "projects.write",
            "reviews.read",
            "reviews.submit",
            "analytics.kpi",
            "analytics.project",
        }
    ),
    "analyst": frozenset(
        {
            "home.view",
            "analytics.kpi",
            "analytics.full",
            "analytics.project",
            "analytics.scd",
        }
    ),
}


def has_permission(user: AuthenticatedUser | None, permission: str) -> bool:
    """Return whether ``user`` has ``permission``; unknown roles fail closed."""
    if user is None:
        return False
    return permission in PERMISSIONS_BY_ROLE.get(str(user.role).lower(), frozenset())


def require_permission(user: AuthenticatedUser | None, permission: str) -> None:
    """Raise AuthorizationError unless the supplied principal has the permission."""
    if user is None:
        raise AuthorizationError("Authentication is required for this operation.")
    if not has_permission(user, permission):
        raise AuthorizationError("You do not have permission to perform this operation.")


def require_any_permission(user: AuthenticatedUser | None, *permissions: str) -> None:
    """Raise unless the supplied principal has at least one requested permission."""
    if not any(has_permission(user, permission) for permission in permissions):
        require_permission(user, permissions[0] if permissions else "")


def requires_permission(permission: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Guard a manager method using its bound authenticated user."""

    def decorate(method: Callable[P, R]) -> Callable[P, R]:
        @wraps(method)
        def guarded(self: Any, *args: P.args, **kwargs: P.kwargs) -> R:
            require_permission(getattr(self, "current_user", None), permission)
            return method(self, *args, **kwargs)

        return guarded

    return decorate


def requires_any_permission(*permissions: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Guard a manager method when any one of its valid access paths is allowed."""

    def decorate(method: Callable[P, R]) -> Callable[P, R]:
        @wraps(method)
        def guarded(self: Any, *args: P.args, **kwargs: P.kwargs) -> R:
            require_any_permission(getattr(self, "current_user", None), *permissions)
            return method(self, *args, **kwargs)

        return guarded

    return decorate
