"""Authentication, role permissions, and fail-closed Streamlit access tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from app import shell
from src.db_manager import DatabaseError
from src.entities import AuthenticatedUser
from src.factory import get_managers
from src.managers.auth_manager import AuthManager, hash_password, verify_password
from src.permissions import (
    AuthenticationError,
    AuthenticationSetupError,
    AuthorizationError,
    has_permission,
)
from auth_support import login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")
EMPLOYEE_PAGE = str(ROOT_DIR / "app" / "pages" / "1_Employee_Management.py")


def _user(role: str, user_id: int = 1) -> AuthenticatedUser:
    return AuthenticatedUser(user_id, f"test_{role}", role)


def test_password_hashing_is_salted_and_verifies_without_plaintext_storage() -> None:
    password = "A-long-demo-password-123!"
    first_hash = hash_password(password)
    second_hash = hash_password(password)

    assert first_hash != second_hash
    assert first_hash.startswith("pbkdf2_sha256$600000$")
    assert verify_password(password, first_hash)
    assert not verify_password("wrong-password", first_hash)
    assert not verify_password(password, "malformed")
    assert password not in first_hash
    assert first_hash not in shell.sanitize_error_message(
        RuntimeError(f"database diagnostic contained {first_hash}")
    )
    with pytest.raises(ValueError, match="12 characters"):
        hash_password("short")


def test_role_permissions_match_confirmed_matrix() -> None:
    assert has_permission(_user("hr"), "employees.write")
    assert has_permission(_user("hr"), "analytics.full")
    assert has_permission(_user("hr"), "projects.read")
    assert not has_permission(_user("hr"), "projects.write")
    assert not has_permission(_user("hr"), "reviews.submit")

    assert has_permission(_user("project_manager"), "employees.directory.read")
    assert not has_permission(_user("project_manager"), "employees.profile.read")
    assert has_permission(_user("project_manager"), "projects.write")
    assert has_permission(_user("project_manager"), "reviews.submit")
    assert not has_permission(_user("project_manager"), "reviews.write")
    assert has_permission(_user("project_manager"), "analytics.project")
    assert not has_permission(_user("project_manager"), "analytics.full")

    assert has_permission(_user("analyst"), "analytics.full")
    assert not has_permission(_user("analyst"), "employees.directory.read")
    assert not has_permission(None, "home.view")
    assert not has_permission(_user("unexpected"), "users.manage")


def test_mock_backend_managers_enforce_permissions_and_reject_missing_identity() -> None:
    employee_mgr, project_mgr, review_mgr, analytics_mgr, auth_mgr = get_managers(use_mock=True)
    with pytest.raises(AuthorizationError, match="Authentication is required"):
        employee_mgr.list_employees()

    pm = _user("project_manager", 7)
    employee_mgr, project_mgr, review_mgr, analytics_mgr, auth_mgr = get_managers(
        use_mock=True,
        current_user=pm,
    )
    assert not employee_mgr.list_employees().empty
    assert employee_mgr.get_employee_assignment_profile(9001) is not None
    with pytest.raises(AuthorizationError):
        employee_mgr.get_employee(9001)
    assert not project_mgr.list_projects().empty
    with pytest.raises(AuthorizationError):
        review_mgr.update_review(1, reviewer_comments="not permitted")
    assert analytics_mgr.kpi_summary()["total_employees"] == 4
    assert not analytics_mgr.project_bottlenecks().empty
    with pytest.raises(AuthorizationError):
        analytics_mgr.yoy_performance_trend()
    with pytest.raises(AuthorizationError):
        auth_mgr.list_users()

    analyst = _user("analyst", 8)
    employee_mgr, project_mgr, review_mgr, analytics_mgr, _ = get_managers(
        use_mock=True,
        current_user=analyst,
    )
    assert analytics_mgr.kpi_summary()["total_reviews"] == 4
    assert not analytics_mgr.employee_scd_history(9001).empty
    with pytest.raises(AuthorizationError):
        employee_mgr.list_employees()
    with pytest.raises(AuthorizationError):
        project_mgr.list_projects()
    with pytest.raises(AuthorizationError):
        review_mgr.list_reviews()


def test_mock_auth_manager_user_admin_and_login() -> None:
    *_, auth_mgr = get_managers(use_mock=True, current_user=_user("admin"))
    user_id = auth_mgr.create_user(
        "new_hr_user",
        "A-long-demo-password-123!",
        "hr",
    )
    users = auth_mgr.list_users()
    created = next(user for user in users if user["user_id"] == user_id)
    assert created["role_name"] == "hr"
    assert "password_hash" not in created

    logged_in = auth_mgr.authenticate("new_hr_user", "A-long-demo-password-123!")
    assert logged_in.role == "hr"
    with pytest.raises(AuthenticationError, match="Invalid username or password"):
        auth_mgr.authenticate("new_hr_user", "incorrect-password")


def test_real_authentication_updates_login_time_and_missing_schema_is_reported() -> None:
    password_hash = hash_password("A-long-demo-password-123!")
    auth_mgr = AuthManager()
    row = {
        "user_id": 25,
        "username": "hr_user",
        "password_hash": password_hash,
        "employee_id": None,
        "is_active": 1,
        "role_name": "hr",
    }
    with patch.object(auth_mgr, "fetch_one", return_value=row), patch.object(
        auth_mgr, "execute_write", return_value=1
    ) as write:
        user = auth_mgr.authenticate("HR_USER", "A-long-demo-password-123!")
    assert user.user_id == 25
    assert user.role == "hr"
    write.assert_called_once()

    with patch.object(
        auth_mgr,
        "fetch_one",
        side_effect=DatabaseError("missing auth table", error_code=1146),
    ):
        with pytest.raises(AuthenticationSetupError, match="sql/10_ddl_rbac.sql"):
            auth_mgr.check_schema()


def test_demo_login_and_page_guard_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    assert not at.exception
    assert any("Sign in to" in str(item.value) for item in at.title)

    login_demo(at, "analyst")
    assert not at.exception
    state = at.session_state[shell.SESSION_STATE_KEY]
    assert state.authenticated_user is not None
    assert state.authenticated_user.role == "analyst"

    direct_page = AppTest.from_file(EMPLOYEE_PAGE, default_timeout=20)
    direct_page.session_state[shell.SESSION_STATE_KEY] = state
    direct_page.run()
    assert not direct_page.exception
    assert any("Access denied" in str(item.value) for item in direct_page.error)
    assert not any(item.label == "Onboard Employee" for item in direct_page.button)
