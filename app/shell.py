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

APP_TITLE = "Employee Analytics & Data Warehouse System"
APP_SUBTITLE = (
    "Operational HR management (OLTP) paired with a Slowly Changing Dimension "
    "Type 2 Star Schema Data Warehouse (OLAP)."
)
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
    msg = str(exc).strip() or exc.__class__.__name__
    candidates: list[str] = [str(s) for s in extra_secrets if s]
    env_pw = os.getenv("DB_PASSWORD", "")
    if env_pw:
        candidates.append(env_pw)
    for secret in candidates:
        if secret and secret in msg:
            msg = msg.replace(secret, "***")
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
        st.caption("Runtime Mode")
        if state.use_mock:
            st.markdown('<span class="mode-badge-demo">[DEMO] Mock Mode</span>', unsafe_allow_html=True)
            st.caption(
                "Using in-memory demonstration managers (`USE_MOCK=1`). "
                "Changes stay in this session only and are not persisted to MySQL."
            )
        elif state.is_ready:
            st.markdown('<span class="mode-badge-real">Real MySQL Mode</span>', unsafe_allow_html=True)
            if state.config_summary:
                st.caption(
                    f"Connected to `{state.config_summary['host']}:{state.config_summary['port']}`"
                )
        else:
            st.markdown('<span class="mode-badge-error">Database Unavailable</span>', unsafe_allow_html=True)
            st.caption(state.error_title or "Database initialization failed.")

        if state.authenticated_user is not None:
            user = state.authenticated_user
            role_label = ROLE_LABELS.get(str(user.role), str(user.role).title())
            st.markdown(f"**{user.username}** · `{role_label}`")
            if user.is_demo:
                st.caption("[DEMO] Role selection is for demonstration only.")
            if st.button("Log out", use_container_width=True, key="sidebar_logout"):
                state.bind_authenticated_user(None)
                st.session_state.pop("login_password", None)
                st.session_state.pop("login_username", None)
                st.rerun()

        btn_label = "Reset Demo Session" if state.use_mock else "Refresh Connection"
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
            "**[DEMO] Mock Mode** — choose a demo role to explore the corresponding permissions. "
            "Demo role selection is not production authentication.",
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
        st.caption("Available demo users: " + ", ".join(role_to_account.values()))
        return

    if state.auth_manager is None:
        st.error("Authentication is unavailable. Check the MySQL connection configuration.")
        return

    if state.auth_setup_error:
        st.error(f"Session validation failed: {state.auth_setup_error}")

    try:
        state.auth_manager.check_schema()
        has_users = state.auth_manager.has_users()
    except AuthenticationSetupError as exc:
        st.error(str(exc))
        st.info(
            "Apply `sql/10_ddl_rbac.sql` to `employee_oltp`, then run "
            "`python -m src.bootstrap_admin` once to create the first Admin account."
        )
        return
    except DatabaseError as exc:
        st.error(f"Could not verify authentication setup: {sanitize_error_message(exc)}")
        return

    if not has_users:
        st.warning("No application accounts exist yet.")
        st.info("Create the first Admin with `python -m src.bootstrap_admin`.")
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
        except (AuthenticationSetupError, DatabaseError) as exc:
            st.session_state["login_error"] = sanitize_error_message(exc)

    with st.form("login_form", clear_on_submit=False):
        st.text_input("Username", key="login_username")
        st.text_input("Password", type="password", key="login_password")
        st.form_submit_button("Sign in", type="primary", on_click=_submit_login)

    if st.session_state.get("login_error"):
        st.error(st.session_state["login_error"])


def has_access(state: AppShellState, permission: str) -> bool:
    """Check a permission for the active session user."""
    return has_permission(state.authenticated_user, permission)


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
                "**[DEMO] Mock Mode Active (`USE_MOCK=1`)** — This application is running with "
                "in-memory demonstration data. Records and edits are **not persisted to MySQL**.",
                icon="🧪",
            )
        else:
            st.error(f"**{state.error_title}:** {state.error_detail}", icon="🚨")
        return

    if state.is_ready:
        summary = state.config_summary or {}
        st.success(
            f"**Real MySQL Database Mode** — Connected to "
            f"`{summary.get('host', 'localhost')}:{summary.get('port', 3306)}` "
            f"(OLTP: `{summary.get('oltp_schema', 'employee_oltp')}`, "
            f"DWH: `{summary.get('dwh_schema', 'employee_dwh')}`).",
            icon="✅",
        )
    else:
        st.error(
            f"**{state.error_title or 'Database Error'}**\n\n"
            f"{state.error_detail or 'Unable to initialize the MySQL backend.'}\n\n"
            "Verify your `.env` or `.streamlit/secrets.toml` settings (never commit real passwords), "
            "ensure MySQL Server is running, or set `USE_MOCK=1` to explore in `[DEMO]` mode.",
            icon="🚨",
        )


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
            "This module requires initialized application managers. Resolve the configuration "
            "or connection issue above (or switch to `USE_MOCK=1`) and click **Refresh Connection** "
            "in the sidebar."
        )
        return

    st.info(
        "This module is currently a navigation placeholder in the Milestone 5 application shell. "
        "Interactive forms, tables, and visualizations will be added in the next Milestone 5 steps.",
        icon="🚧",
    )

    col1, col2 = st.columns([2, 1])
    with col1:
        st.subheader("Planned Capabilities")
        for item in planned_capabilities:
            st.markdown(f"- {item}")
    with col2:
        st.subheader("Connected Backend")
        st.markdown(f"- **Layer:** `{backend_layer}`")
        st.markdown(f"- **Active Mode:** `{state.mode_label}`")
        st.markdown("- **Session Status:** Ready")
