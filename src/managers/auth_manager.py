"""Persistent authentication and user administration for the OLTP application."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from typing import Any

from src.db_manager import DatabaseError
from src.entities.user import AuthenticatedUser
from src.managers.base_manager import BaseManager
from src.permissions import (
    AuthenticationError,
    AuthenticationSetupError,
    ROLE_LABELS,
    require_permission,
    requires_permission,
)

_PBKDF2_ITERATIONS = 600_000
_HASH_ALGORITHM = "pbkdf2_sha256"
_USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{3,64}$")
_VALID_ROLES = frozenset(ROLE_LABELS)


def hash_password(password: str) -> str:
    """Return a versioned salted PBKDF2-HMAC-SHA256 password hash."""
    if not isinstance(password, str) or len(password) < 12:
        raise ValueError("Password must contain at least 12 characters.")
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    salt_text = base64.urlsafe_b64encode(salt).decode("ascii").rstrip("=")
    derived_text = base64.urlsafe_b64encode(derived).decode("ascii").rstrip("=")
    return f"{_HASH_ALGORITHM}${_PBKDF2_ITERATIONS}${salt_text}${derived_text}"


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against the supported versioned PBKDF2 hash format."""
    try:
        algorithm, raw_iterations, salt_text, expected_text = password_hash.split("$", 3)
        if algorithm != _HASH_ALGORITHM:
            return False
        iterations = int(raw_iterations)
        if iterations < 100_000 or iterations > 2_000_000:
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(expected_text + "=" * (-len(expected_text) % 4))
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(derived, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def _normalize_username(username: str) -> str:
    value = str(username).strip().lower()
    if not _USERNAME_PATTERN.fullmatch(value):
        raise ValueError("Username must be 3-64 letters, digits, dots, underscores, or hyphens.")
    return value


class AuthManager(BaseManager):
    """Database-backed login and administration of application users."""

    def check_schema(self) -> None:
        """Verify the auth tables exist, translating a missing migration into a setup message."""
        try:
            self.fetch_one("SELECT role_id FROM Roles LIMIT 1", schema="oltp")
            self.fetch_one("SELECT user_id FROM Users LIMIT 1", schema="oltp")
        except DatabaseError as exc:
            if exc.error_code == 1146:
                raise AuthenticationSetupError(
                    "Authentication tables are not installed. Apply sql/10_ddl_rbac.sql "
                    "to the employee_oltp schema."
                ) from exc
            raise

    def has_users(self) -> bool:
        row = self.fetch_one("SELECT COUNT(*) AS user_count FROM Users", schema="oltp")
        return bool(row and int(row["user_count"]) > 0)

    def get_authenticated_user(self, user_id: int) -> AuthenticatedUser | None:
        """Refresh a session principal and revoke it when the account is inactive."""
        row = self.fetch_one(
            """
            SELECT u.user_id, u.username, u.employee_id, u.is_active, r.role_name
            FROM Users u
            INNER JOIN Roles r ON r.role_id = u.role_id
            WHERE u.user_id = %s
            """,
            (int(user_id),),
            schema="oltp",
        )
        if row is None or not bool(row["is_active"]):
            return None
        role_name = str(row["role_name"]).lower()
        if role_name not in _VALID_ROLES:
            return None
        return AuthenticatedUser(
            user_id=int(row["user_id"]),
            username=str(row["username"]),
            role=role_name,
            employee_id=int(row["employee_id"]) if row["employee_id"] is not None else None,
        )

    def authenticate(self, username: str, password: str) -> AuthenticatedUser:
        """Authenticate credentials without revealing whether a username exists or is active."""
        try:
            normalized = _normalize_username(username)
            row = self.fetch_one(
                """
                SELECT u.user_id, u.username, u.password_hash, u.employee_id,
                       u.is_active, r.role_name
                FROM Users u
                INNER JOIN Roles r ON r.role_id = u.role_id
                WHERE u.username = %s
                """,
                (normalized,),
                schema="oltp",
            )
        except DatabaseError as exc:
            if exc.error_code == 1146:
                raise AuthenticationSetupError(
                    "Authentication tables are not installed. Apply sql/10_ddl_rbac.sql "
                    "to the employee_oltp schema."
                ) from exc
            raise
        except ValueError:
            row = None

        if (
            row is None
            or not bool(row["is_active"])
            or not verify_password(password, str(row["password_hash"]))
        ):
            raise AuthenticationError("Invalid username or password.")

        role_name = str(row["role_name"]).lower()
        if role_name not in _VALID_ROLES:
            raise AuthenticationError("Invalid username or password.")

        self.execute_write(
            "UPDATE Users SET last_login_at = UTC_TIMESTAMP() WHERE user_id = %s",
            (int(row["user_id"]),),
            schema="oltp",
        )
        return AuthenticatedUser(
            user_id=int(row["user_id"]),
            username=str(row["username"]),
            role=role_name,
            employee_id=int(row["employee_id"]) if row["employee_id"] is not None else None,
        )

    def create_user(
        self,
        username: str,
        password: str,
        role: str,
        employee_id: int | None = None,
    ) -> int:
        """Create an active account with a single predefined role."""
        self._require_admin()
        normalized = _normalize_username(username)
        role_name = str(role).strip().lower()
        if role_name not in _VALID_ROLES:
            raise ValueError(f"Unknown role {role!r}.")
        if employee_id is not None and int(employee_id) <= 0:
            raise ValueError("employee_id must be a positive integer.")

        role_row = self.fetch_one(
            "SELECT role_id FROM Roles WHERE role_name = %s",
            (role_name,),
            schema="oltp",
        )
        if role_row is None:
            raise ValueError(f"Role {role_name!r} is not installed.")
        return self.execute_write(
            """
            INSERT INTO Users (username, password_hash, role_id, employee_id, is_active)
            VALUES (%s, %s, %s, %s, 1)
            """,
            (normalized, hash_password(password), int(role_row["role_id"]), employee_id),
            schema="oltp",
        )

    @requires_permission("users.manage")
    def list_users(self) -> list[dict[str, Any]]:
        """Return account details without password hashes."""
        return self.fetch_all(
            """
            SELECT u.user_id, u.username, u.employee_id, u.is_active,
                   u.created_at, u.last_login_at, r.role_name
            FROM Users u
            INNER JOIN Roles r ON r.role_id = u.role_id
            ORDER BY u.username ASC
            """,
            schema="oltp",
        )

    @requires_permission("users.manage")
    def change_role(self, user_id: int, role: str) -> bool:
        """Change an account's role while preventing the last active admin being demoted."""
        role_name = str(role).strip().lower()
        if role_name not in _VALID_ROLES:
            raise ValueError(f"Unknown role {role!r}.")
        role_row = self.fetch_one(
            "SELECT role_id FROM Roles WHERE role_name = %s",
            (role_name,),
            schema="oltp",
        )
        if role_row is None:
            raise ValueError(f"Role {role_name!r} is not installed.")

        with self.transaction(schema="oltp") as cur:
            cur.execute(
                """
                SELECT u.user_id, r.role_name
                FROM Users u
                INNER JOIN Roles r ON r.role_id = u.role_id
                WHERE u.user_id = %s AND u.is_active = 1
                FOR UPDATE
                """,
                (int(user_id),),
            )
            target = cur.fetchone()
            if target is None:
                return False
            if (
                self.current_user is not None
                and int(user_id) == self.current_user.user_id
                and role_name != "admin"
            ):
                raise ValueError("You cannot change your own Admin role.")
            if target["role_name"] == "admin" and role_name != "admin":
                self._ensure_other_active_admin(cur, int(user_id))
            cur.execute(
                "UPDATE Users SET role_id = %s WHERE user_id = %s",
                (int(role_row["role_id"]), int(user_id)),
            )
            return bool(cur.rowcount)

    @requires_permission("users.manage")
    def set_active(self, user_id: int, is_active: bool) -> bool:
        """Activate or deactivate an account without allowing the last admin to be locked out."""
        target_id = int(user_id)
        if self.current_user is not None and target_id == self.current_user.user_id and not is_active:
            raise ValueError("You cannot deactivate your own account.")
        with self.transaction(schema="oltp") as cur:
            cur.execute(
                """
                SELECT u.user_id, r.role_name
                FROM Users u
                INNER JOIN Roles r ON r.role_id = u.role_id
                WHERE u.user_id = %s AND u.is_active != %s
                FOR UPDATE
                """,
                (target_id, int(bool(is_active))),
            )
            target = cur.fetchone()
            if target is None:
                return False
            if target["role_name"] == "admin" and not is_active:
                self._ensure_other_active_admin(cur, target_id)
            cur.execute(
                "UPDATE Users SET is_active = %s WHERE user_id = %s",
                (int(bool(is_active)), target_id),
            )
            return bool(cur.rowcount)

    @requires_permission("users.manage")
    def reset_password(self, user_id: int, password: str) -> bool:
        """Replace an account's password hash; the plaintext is never persisted."""
        return bool(
            self.execute_write(
                "UPDATE Users SET password_hash = %s WHERE user_id = %s",
                (hash_password(password), int(user_id)),
                schema="oltp",
            )
        )

    def bootstrap_first_admin(self, username: str, password: str) -> int:
        """Create the initial admin only when the user table is empty (CLI bootstrap only)."""
        normalized = _normalize_username(username)
        password_hash = hash_password(password)
        with self.transaction(schema="oltp") as cur:
            cur.execute("SELECT role_id FROM Roles WHERE role_name = 'admin' FOR UPDATE")
            role_row = cur.fetchone()
            if role_row is None:
                raise AuthenticationSetupError("The RBAC roles are not installed.")
            cur.execute("SELECT user_id FROM Users LIMIT 1 FOR UPDATE")
            if cur.fetchone() is not None:
                raise ValueError("An account already exists; use Admin user management instead.")
            cur.execute(
                """
                INSERT INTO Users (username, password_hash, role_id, is_active)
                VALUES (%s, %s, %s, 1)
                """,
                (normalized, password_hash, int(role_row["role_id"])),
            )
            return int(cur.lastrowid or 0)

    def _require_admin(self) -> None:
        require_permission(self.current_user, "users.manage")

    @staticmethod
    def _ensure_other_active_admin(cur: Any, excluded_user_id: int) -> None:
        cur.execute(
            """
            SELECT u.user_id
            FROM Users u
            INNER JOIN Roles r ON r.role_id = u.role_id
            WHERE u.is_active = 1 AND r.role_name = 'admin'
            FOR UPDATE
            """
        )
        admin_ids = {int(row["user_id"]) for row in cur.fetchall()}
        if admin_ids <= {excluded_user_id}:
            raise ValueError("At least one active Admin account must remain.")
