"""Explicit test principal and Streamlit demo-login helper."""

from __future__ import annotations

from src.entities.user import AuthenticatedUser

TEST_ADMIN_USER = AuthenticatedUser(
    user_id=999_999,
    username="test_admin",
    role="admin",
)


def login_demo(at, role: str = "admin"):
    """Sign in through the public demo-role selector in a Streamlit AppTest."""
    at.selectbox(key="demo_login_role").set_value(role).run()
    at.button(key="demo_login_submit").click().run()
    return at


def bind_test_user(at, user: AuthenticatedUser = TEST_ADMIN_USER):
    """Bind an explicit test principal for AppTests that use mocked real-mode managers."""
    state = at.session_state["app_shell_state"]
    if state.auth_manager is not None:
        state.auth_manager.get_authenticated_user = lambda user_id: user
    state.bind_authenticated_user(user)
    at.run()
    return at
