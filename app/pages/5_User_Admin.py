"""Admin-only account and role management page."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.shell import (  # noqa: E402
    ROLE_LABELS,
    initialize_app_state,
    inject_shell_styles,
    render_mode_banner,
    require_page_access,
    sanitize_error_message,
)


def _render_create_user(auth_manager: Any) -> None:
    st.subheader("Create account")
    with st.form("create_user_form", clear_on_submit=True):
        username = st.text_input("Username")
        password = st.text_input("Initial password (12+ characters)", type="password")
        role = st.selectbox(
            "Role",
            options=list(ROLE_LABELS),
            format_func=lambda value: ROLE_LABELS[value],
        )
        employee_id = st.number_input(
            "Employee ID (optional)",
            min_value=0,
            step=1,
            help="Leave as 0 if this account is not linked to an employee.",
        )
        submitted = st.form_submit_button("Create account", type="primary")

    if not submitted:
        return
    try:
        auth_manager.create_user(
            username,
            password,
            role,
            employee_id=int(employee_id) or None,
        )
        st.success(f"Account `{username.strip().lower()}` created.")
    except Exception as exc:
        st.error(f"Could not create account: {sanitize_error_message(exc)}")


def _render_update_user(auth_manager: Any, users: list[dict[str, Any]]) -> None:
    st.subheader("Update account")
    if not users:
        st.info("No accounts are available.")
        return

    user_by_id = {int(user["user_id"]): user for user in users}
    selected_id = st.selectbox(
        "Account",
        options=list(user_by_id),
        format_func=lambda user_id: (
            f"{user_by_id[user_id]['username']} ("
            f"{ROLE_LABELS.get(str(user_by_id[user_id]['role_name']), user_by_id[user_id]['role_name'])})"
        ),
        key="admin_user_choice",
    )
    selected = user_by_id[int(selected_id)]
    with st.form(f"update_user_form_{selected_id}"):
        new_role = st.selectbox(
            "Role",
            options=list(ROLE_LABELS),
            index=list(ROLE_LABELS).index(str(selected["role_name"])),
            format_func=lambda value: ROLE_LABELS[value],
        )
        is_active = st.checkbox("Account active", value=bool(selected["is_active"]))
        save_changes = st.form_submit_button("Save account changes")

    if save_changes:
        try:
            if new_role != selected["role_name"]:
                auth_manager.change_role(int(selected_id), new_role)
            if bool(is_active) != bool(selected["is_active"]):
                auth_manager.set_active(int(selected_id), bool(is_active))
            st.success("Account settings updated.")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not update account: {sanitize_error_message(exc)}")

    with st.form(f"reset_password_form_{selected_id}", clear_on_submit=True):
        new_password = st.text_input("New password (12+ characters)", type="password")
        reset = st.form_submit_button("Reset password")
    if reset:
        try:
            auth_manager.reset_password(int(selected_id), new_password)
            st.success("Password reset.")
        except Exception as exc:
            st.error(f"Could not reset password: {sanitize_error_message(exc)}")


def render_page() -> None:
    inject_shell_styles()
    state = initialize_app_state()
    st.title("🔐 User & Role Management")
    st.caption("Create accounts, assign roles, disable access, and reset passwords.")
    render_mode_banner(state)
    if not require_page_access(state, "users.manage", "User & Role Management"):
        return
    if state.auth_manager is None:
        st.error("Account management is temporarily unavailable.")
        return

    try:
        users = state.auth_manager.list_users()
    except Exception as exc:
        st.error(f"Could not load accounts: {sanitize_error_message(exc)}")
        return

    display_rows = [
        {
            "Username": row["username"],
            "Role": ROLE_LABELS.get(str(row["role_name"]), str(row["role_name"])),
            "Employee ID": row.get("employee_id"),
            "Status": "Active" if bool(row["is_active"]) else "Inactive",
            "Created": row.get("created_at"),
            "Last Sign-in": row.get("last_login_at"),
        }
        for row in users
    ]
    st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True)

    create_tab, update_tab = st.tabs(["Create account", "Update account"])
    with create_tab:
        _render_create_user(state.auth_manager)
    with update_tab:
        _render_update_user(state.auth_manager, users)


render_page()
