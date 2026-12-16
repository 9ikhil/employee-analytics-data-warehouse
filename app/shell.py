"""Shared Streamlit shell state, safe manager initialization, and UI helpers.

Centralizes session-scoped manager initialization using ``src.config.load_config``,
``src.factory.should_use_mock``, and ``src.factory.get_managers`` so pages do not
re-open database connections on every rerun or duplicate factory/config logic.
"""

from __future__ import annotations

import itertools
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.config import ConfigurationError, load_config  # noqa: E402
from src.db_manager import DatabaseConnection, DatabaseError  # noqa: E402
from src.entities.user import AuthenticatedUser  # noqa: E402
from src.factory import get_managers, should_use_mock  # noqa: E402
from src.managers.auth_manager import ROLE_LABELS  # noqa: E402
from src.permissions import (  # noqa: E402
    AuthenticationError,
    AuthenticationSetupError,
    has_permission,
)

APP_TITLE = "Employee Analytics & Workforce Management"
APP_SUBTITLE = "Manage employee records, projects, performance reviews, and workforce insights."
SESSION_STATE_KEY = "app_shell_state"
_STATE_GENERATION = itertools.count(1)


@dataclass
class AppShellState:
    """Session-cached application mode, managers, and safe diagnostic metadata."""

    use_mock: bool
    mode_label: str
    initialized: bool
    connection_ok: bool
    employee_manager: Any = None
    project_manager: Any = None
    review_manager: Any = None
    analytics_manager: Any = None
    auth_manager: Any = None
    authenticated_user: AuthenticatedUser | None = None
    auth_setup_error: str | None = None
    config_summary: dict[str, Any] | None = None
    error_title: str | None = None
    error_detail: str | None = None
    generation: int = field(default_factory=lambda: next(_STATE_GENERATION))

    @property
    def is_ready(self) -> bool:
        """Return True when managers are initialized and ready for UI use."""
        return self.initialized and (self.use_mock or self.connection_ok)

    def bind_authenticated_user(self, user: AuthenticatedUser | None) -> None:
        """Bind or clear the principal on each backend manager."""
        self.authenticated_user = user
        self.auth_setup_error = None
        for manager in (
            self.employee_manager,
            self.project_manager,
            self.review_manager,
            self.analytics_manager,
            self.auth_manager,
        ):
            if manager is not None:
                manager.set_current_user(user)


def sanitize_error_message(exc: BaseException, extra_secrets: Sequence[str] = ()) -> str:
    """Return a user-safe error string with any secret/password values redacted."""
    if not isinstance(exc, (ValueError, TypeError)):
        return "The request could not be completed. Please try again or contact an administrator."

    msg = str(exc).strip() or exc.__class__.__name__
    candidates: list[str] = [str(s) for s in extra_secrets if s]
    env_pw = os.getenv("DB_PASSWORD", "")
    if env_pw:
        candidates.append(env_pw)
    for secret in candidates:
        if secret and secret in msg:
            msg = msg.replace(secret, "***")
    lowered = msg.lower()
    if "dim_date coverage" in lowered:
        return "Review dates must be between January 1, 2015 and December 31, 2035."
    if "cannot precede employee hire_date" in lowered:
        return "A review date cannot be before the employee's hire date."
    if "cannot be earlier than employee hire_date" in lowered:
        return "An assignment cannot start before the employee's hire date."
    if "cannot precede project start_date" in lowered:
        return "An assignment cannot start before the project's start date."
    if "cannot be after project end_date" in lowered:
        return "An assignment cannot be scheduled after the project's end date."
    msg = re.sub(
        r"pbkdf2_sha256\$\d+\$[A-Za-z0-9_-]+\$[A-Za-z0-9_-]+",
        "***",
        msg,
    )
    return msg


def initialize_app_state(force_reload: bool = False) -> AppShellState:
    """Initialize managers once per Streamlit session and cache them in ``st.session_state``."""
    if not force_reload and SESSION_STATE_KEY in st.session_state:
        cached = st.session_state[SESSION_STATE_KEY]
        if isinstance(cached, AppShellState):
            return cached

    try:
        use_mock = should_use_mock()
    except Exception as exc:
        state = AppShellState(
            use_mock=False,
            mode_label="Configuration Error",
            initialized=False,
            connection_ok=False,
            error_title="Invalid Mode Configuration",
            error_detail=sanitize_error_message(exc),
        )
        st.session_state[SESSION_STATE_KEY] = state
        return state

    if use_mock:
        try:
            emp_mgr, proj_mgr, rev_mgr, analytics_mgr, auth_mgr = get_managers(use_mock=True)
            state = AppShellState(
                use_mock=True,
                mode_label="[DEMO] Mock Mode",
                initialized=True,
                connection_ok=False,
                employee_manager=emp_mgr,
                project_manager=proj_mgr,
                review_manager=rev_mgr,
                analytics_manager=analytics_mgr,
                auth_manager=auth_mgr,
            )
        except Exception as exc:
            state = AppShellState(
                use_mock=True,
                mode_label="[DEMO] Mock Mode",
                initialized=False,
                connection_ok=False,
                error_title="Mock Initialization Failed",
                error_detail=sanitize_error_message(exc),
            )
        st.session_state[SESSION_STATE_KEY] = state
        return state

    secret_password = ""
    config_summary: dict[str, Any] | None = None
    try:
        cfg = load_config()
        secret_password = cfg.password
        config_summary = {
            "host": cfg.host,
            "port": cfg.port,
            "staging_schema": cfg.staging_schema,
            "oltp_schema": cfg.oltp_schema,
            "dwh_schema": cfg.dwh_schema,
        }
        emp_mgr, proj_mgr, rev_mgr, analytics_mgr, auth_mgr = get_managers(use_mock=False)
        DatabaseConnection.get_instance(config=cfg).get_connection("oltp")
        state = AppShellState(
            use_mock=False,
            mode_label="Real MySQL Database Mode",
            initialized=True,
            connection_ok=True,
            employee_manager=emp_mgr,
            project_manager=proj_mgr,
            review_manager=rev_mgr,
            analytics_manager=analytics_mgr,
            auth_manager=auth_mgr,
            config_summary=config_summary,
        )
    except ConfigurationError as exc:
        state = AppShellState(
            use_mock=False,
            mode_label="Real MySQL Database Mode",
            initialized=False,
            connection_ok=False,
            config_summary=config_summary,
            error_title="Missing or Invalid Database Configuration",
            error_detail=sanitize_error_message(exc, (secret_password,)),
        )
    except DatabaseError as exc:
        state = AppShellState(
            use_mock=False,
            mode_label="Real MySQL Database Mode",
            initialized=False,
            connection_ok=False,
            config_summary=config_summary,
            error_title="MySQL Connection Failed",
            error_detail=sanitize_error_message(exc, (secret_password,)),
        )
    except Exception as exc:
        state = AppShellState(
            use_mock=False,
            mode_label="Real MySQL Database Mode",
            initialized=False,
            connection_ok=False,
            config_summary=config_summary,
            error_title="Backend Initialization Failed",
            error_detail=sanitize_error_message(exc, (secret_password,)),
        )

    st.session_state[SESSION_STATE_KEY] = state
    return state


def inject_shell_styles() -> None:
    """Apply subtle, consistent visual styling across all multipage views."""
    st.markdown(
        """
        <style>
        .shell-card {
            border: 1px solid rgba(128, 128, 128, 0.25);
            border-radius: 0.6rem;
            padding: 1rem 1.15rem;
            margin-bottom: 0.75rem;
            background-color: rgba(128, 128, 128, 0.04);
        }
        .shell-card h4 {
            margin-top: 0;
            margin-bottom: 0.4rem;
        }
        .mode-badge-demo {
            display: inline-block;
            padding: 0.2rem 0.6rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            background-color: rgba(245, 158, 11, 0.18);
            color: #b45309;
            border: 1px solid rgba(245, 158, 11, 0.45);
        }
        .mode-badge-real {
            display: inline-block;
            padding: 0.2rem 0.6rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            background-color: rgba(16, 185, 129, 0.16);
            color: #047857;
            border: 1px solid rgba(16, 185, 129, 0.4);
        }
        .mode-badge-error {
            display: inline-block;
            padding: 0.2rem 0.6rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            background-color: rgba(239, 68, 68, 0.15);
            color: #b91c1c;
            border: 1px solid rgba(239, 68, 68, 0.4);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_status(state: AppShellState) -> None:
    """Render mode indicator and safe connection diagnostics in the sidebar."""
    with st.sidebar:
        st.divider()
        st.caption("Workspace")
        if state.use_mock:
            st.markdown('<span class="mode-badge-demo">[DEMO] Demo Mode</span>', unsafe_allow_html=True)
            st.caption(
                "You are using sample data. Changes are temporary and can be cleared with Reset Demo Data."
            )
        elif state.is_ready:
            st.markdown('<span class="mode-badge-real">Live Workspace</span>', unsafe_allow_html=True)
        else:
            st.markdown('<span class="mode-badge-error">Workspace Unavailable</span>', unsafe_allow_html=True)
            st.caption("The workspace could not be loaded. Please try again or contact an administrator.")

        if state.authenticated_user is not None:
            user = state.authenticated_user
            role_label = ROLE_LABELS.get(str(user.role), str(user.role).title())
            st.markdown(f"**{user.username}** · `{role_label}`")
            if user.is_demo:
                st.caption("[DEMO] Demo account")
            if st.button("Log out", use_container_width=True, key="sidebar_logout"):
                state.bind_authenticated_user(None)
                st.session_state.pop("login_password", None)
                st.session_state.pop("login_username", None)
                st.rerun()

        btn_label = "Reset Demo Data" if state.use_mock else "Retry"
        if st.button(btn_label, use_container_width=True, key="sidebar_refresh_conn"):
            if not state.use_mock:
                DatabaseConnection.reset_instance()
            new_state = initialize_app_state(force_reload=True)
            new_state.generation = max(new_state.generation, state.generation + 1)
            st.rerun()


def render_login_screen(state: AppShellState) -> None:
    """Render a fail-closed login screen for real and demo modes."""
    if not state.use_mock:
        render_mode_banner(state)
    st.title(f"Sign in to {APP_TITLE}")

    if state.use_mock:
        st.warning(
            "**[DEMO] Demo Mode** — choose a role to preview the features available to that role.",
            icon="🧪",
        )
        if state.auth_manager is None:
            st.error("Demo authentication is unavailable.")
            return
        accounts = state.auth_manager.available_demo_roles()
        if not accounts:
            st.error("No active demo roles are available.")
            return
        role_to_account = {item["role"]: item["username"] for item in accounts}
        selected_role = st.selectbox(
            "Demo role",
            options=list(role_to_account),
            format_func=lambda role: ROLE_LABELS.get(role, role.title()),
            key="demo_login_role",
        )
        if st.button("Enter demo", type="primary", key="demo_login_submit"):
            try:
                state.bind_authenticated_user(state.auth_manager.login_as_role(selected_role))
                st.rerun()
            except AuthenticationError as exc:
                st.error(str(exc))
        st.caption("Choose a role to explore its available features.")
        return

    if state.auth_manager is None:
        st.error("Sign-in is temporarily unavailable. Please try again or contact an administrator.")
        return

    if state.auth_setup_error:
        st.error("Your session could not be verified. Please sign in again.")

    try:
        state.auth_manager.check_schema()
        has_users = state.auth_manager.has_users()
    except AuthenticationSetupError:
        st.error("Account access is not ready yet.")
        st.info("Please ask an administrator to finish setting up account access.")
        return
    except DatabaseError:
        st.error("Sign-in is temporarily unavailable. Please try again or contact an administrator.")
        return

    if not has_users:
        st.warning("No application accounts exist yet.")
        st.info("Please ask an administrator to create the first account.")
        return

    def _submit_login() -> None:
        try:
            user = state.auth_manager.authenticate(
                st.session_state.get("login_username", ""),
                st.session_state.get("login_password", ""),
            )
            state.bind_authenticated_user(user)
            st.session_state.pop("login_password", None)
            st.session_state.pop("login_username", None)
            st.session_state.pop("login_error", None)
        except AuthenticationError:
            st.session_state["login_error"] = "Invalid username or password."
        except (AuthenticationSetupError, DatabaseError):
            st.session_state["login_error"] = (
                "Sign-in is temporarily unavailable. Please try again or contact an administrator."
            )

    with st.form("login_form", clear_on_submit=False):
        st.text_input("Username", key="login_username")
        st.text_input("Password", type="password", key="login_password")
        st.form_submit_button("Sign in", type="primary", on_click=_submit_login)

    if st.session_state.get("login_error"):
        st.error(st.session_state["login_error"])


def has_access(state: AppShellState, permission: str) -> bool:
    """Check a permission for the active session user."""
    return has_permission(state.authenticated_user, permission)


def user_facing_column_name(column: str) -> str:
    """Convert internal dataframe field names into concise labels for the UI."""
    labels = {
        "employee_id": "Employee ID",
        "project_id": "Project ID",
        "review_id": "Review ID",
        "assignment_id": "Assignment ID",
        "department_id": "Department ID",
        "manager_id": "Manager ID",
        "first_name": "First Name",
        "last_name": "Last Name",
        "full_name": "Employee",
        "department_name": "Department",
        "project_name": "Project",
        "project_status": "Project Status",
        "job_role": "Job Role",
        "job_level": "Job Level",
        "monthly_income": "Monthly Income",
        "hire_date": "Hire Date",
        "years_at_company": "Years at Company",
        "marital_status": "Marital Status",
        "role_on_project": "Role on Project",
        "allocation_pct": "Allocation (%)",
        "assigned_date": "Assigned Date",
        "review_date": "Review Date",
        "performance_rating": "Performance Rating",
        "job_satisfaction": "Job Satisfaction",
        "work_life_balance": "Work-Life Balance",
        "environment_satisfaction": "Environment Satisfaction",
        "assigned_count": "Assigned Employees",
    }
    return labels.get(column, column.replace("_", " ").title().replace(" Id", " ID"))


def require_page_access(state: AppShellState, permission: str, page_name: str) -> bool:
    """Render an access-denied message and return False for unauthorized page execution."""
    if not state.is_ready:
        return False
    if state.authenticated_user is None:
        st.warning("Sign in to access this page.")
        return False
    if not has_permission(state.authenticated_user, permission):
        st.error(f"Access denied: your role cannot access {page_name}.")
        return False
    return True


def render_mode_banner(state: AppShellState) -> None:
    """Display the active mode notice or sanitized error state at the top of a page."""
    if state.use_mock:
        if state.is_ready:
            st.warning(
                "**[DEMO] Demo Mode** — You are using sample data. Changes are temporary and can be cleared "
                "with **Reset Demo Data**.",
                icon="🧪",
            )
        else:
            st.error(
                "**Demo Workspace Unavailable**\n\n"
                "Please try again or contact an administrator.",
                icon="🚨",
            )
        return

    if state.is_ready:
        st.success(
            "**Live Workspace** — Your changes are saved.",
            icon="✅",
        )
    else:
        title = state.error_title or "Workspace Unavailable"
        st.error(
            f"**{title}**\n\n"
            "The workspace could not be loaded. Please review the guidance below.",
            icon="🚨",
        )
        if state.error_title == "Missing or Invalid Database Configuration" and state.error_detail:
            st.info(f"Configuration needed: {state.error_detail}")
        elif state.error_title == "MySQL Connection Failed":
            st.info(
                "Check that the database service is running and reachable, the connection "
                "settings are correct, and the database allows connections from this app."
            )
        elif state.error_title == "Invalid Mode Configuration" and state.error_detail:
            st.info(state.error_detail)


def render_module_placeholder(
    state: AppShellState,
    *,
    title: str,
    subtitle: str,
    planned_capabilities: Sequence[str],
    backend_layer: str,
) -> None:
    """Render a consistent placeholder layout for upcoming Milestone 5 pages."""
    st.title(title)
    st.caption(subtitle)
    render_mode_banner(state)

    if not state.is_ready:
        st.info(
            "This section is temporarily unavailable. Please try again or contact an administrator."
        )
        return

    st.info(
        "This section is coming soon.",
        icon="🚧",
    )
