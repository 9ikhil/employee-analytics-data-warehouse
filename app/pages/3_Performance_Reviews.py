"""Performance Reviews page: paginated directory, review submission, detail view, and controlled updates."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.shell import (  # noqa: E402
    initialize_app_state,
    has_access,
    inject_shell_styles,
    render_mode_banner,
    require_page_access,
    sanitize_error_message,
)
from src.db_manager import DatabaseError  # noqa: E402
from src.entities._helpers import coerce_date  # noqa: E402
from src.entities.review import Review  # noqa: E402


def _parse_optional_positive_int(raw_value: str, field_label: str) -> int | None:
    """Parse an optional positive integer text field, returning None when blank."""
    text = str(raw_value).strip()
    if not text:
        return None
    if not text.isdigit() or int(text) <= 0:
        raise ValueError(f"{field_label} must be a positive whole number when provided.")
    return int(text)


def _load_project_options(proj_mgr: Any) -> tuple[list[int], dict[int, str]]:
    """Load project IDs and display labels via ProjectManager.list_projects()."""
    projects_df = proj_mgr.list_projects(limit=200, offset=0)
    if projects_df.empty:
        return [], {}
    project_ids = [int(pid) for pid in projects_df["project_id"].tolist()]
    project_labels = {
        int(row["project_id"]): f"{row['project_name']} (ID {int(row['project_id'])} — {row['status']})"
        for _, row in projects_df.iterrows()
    }
    return project_ids, project_labels


def _render_directory_tab(
    rev_mgr: Any,
    project_ids: list[int],
    project_labels: dict[int, str],
    use_mock: bool,
) -> None:
    """Render paginated, filterable review directory."""
    st.subheader("Performance Review Directory")
    if use_mock:
        st.caption("[DEMO] Displaying in-memory demonstration reviews only.")
    else:
        st.caption(
            "Paginated query against `employee_oltp.Reviews` ordered newest-first "
            "(never fetches all 100k reviews into memory)."
        )

    f1, f2, f3 = st.columns([1.5, 2, 1])
    with f1:
        emp_filter_raw = st.text_input(
            "Filter by Employee ID (optional)",
            placeholder="e.g. 35 or leave blank",
            key="rev_dir_emp",
        )
    with f2:
        proj_options: list[int] = [0, *project_ids]
        selected_proj_opt = st.selectbox(
            "Filter by Project",
            options=proj_options,
            index=0,
            format_func=lambda pid: "All Projects" if pid == 0 else project_labels.get(pid, str(pid)),
            key="rev_dir_proj",
        )
        selected_proj_id = None if int(selected_proj_opt) == 0 else int(selected_proj_opt)
    with f3:
        page_size = st.selectbox("Rows per page", options=[25, 50, 100], index=0, key="rev_dir_limit")

    d_col1, d_col2, d_col3 = st.columns([1, 1, 1])
    with d_col1:
        use_date_range = st.checkbox("Filter by Review Date Range", value=False, key="rev_dir_use_dates")
    with d_col2:
        start_date = st.date_input(
            "From Date",
            value=date(2020, 1, 1),
            disabled=not use_date_range,
            key="rev_dir_start_date",
        )
    with d_col3:
        end_date = st.date_input(
            "To Date",
            value=date.today(),
            disabled=not use_date_range,
            key="rev_dir_end_date",
        )

    try:
        emp_filter_id = _parse_optional_positive_int(emp_filter_raw, "Employee ID filter")
    except ValueError as exc:
        st.error(sanitize_error_message(exc))
        return

    filter_sig = (
        emp_filter_id,
        selected_proj_id,
        int(page_size),
        bool(use_date_range),
        start_date if use_date_range else None,
        end_date if use_date_range else None,
    )
    if st.session_state.get("rev_dir_filter_sig") != filter_sig:
        st.session_state["rev_dir_filter_sig"] = filter_sig
        st.session_state["rev_dir_page"] = 1

    page_num = int(st.session_state.get("rev_dir_page", 1))
    offset = (page_num - 1) * int(page_size)

    try:
        df = rev_mgr.list_reviews(
            employee_id=emp_filter_id,
            project_id=selected_proj_id,
            limit=int(page_size),
            offset=offset,
            start_date=start_date if use_date_range else None,
            end_date=end_date if use_date_range else None,
        )
    except (ValueError, DatabaseError) as exc:
        st.error(f"Could not filter reviews: {sanitize_error_message(exc)}")
        return
    except Exception as exc:
        st.error(f"Failed to load reviews: {sanitize_error_message(exc)}")
        return

    nav_l, nav_m, nav_r = st.columns([1, 2, 1])
    with nav_l:
        if st.button("Previous Page", disabled=page_num <= 1, key="rev_dir_prev"):
            st.session_state["rev_dir_page"] = max(1, page_num - 1)
            st.rerun()
    with nav_m:
        st.caption(f"Page {page_num} | Showing up to {page_size} reviews starting at offset {offset}")
    with nav_r:
        if st.button("Next Page", disabled=len(df) < int(page_size), key="rev_dir_next"):
            st.session_state["rev_dir_page"] = page_num + 1
            st.rerun()

    if df.empty:
        st.info("No performance reviews match the selected filters.")
        return

    display_df = df.copy()
    if "project_name" in display_df.columns:
        display_df["project_name"] = display_df["project_name"].fillna("No Project")

    show_cols = [
        col
        for col in (
            "review_id",
            "employee_id",
            "employee_name",
            "project_id",
            "project_name",
            "review_date",
            "performance_rating",
            "job_satisfaction",
            "work_life_balance",
            "environment_satisfaction",
        )
        if col in display_df.columns
    ]
    st.dataframe(display_df[show_cols], use_container_width=True, hide_index=True)


def _render_submit_tab(
    rev_mgr: Any,
    emp_mgr: Any,
    project_ids: list[int],
    project_labels: dict[int, str],
    use_mock: bool,
) -> None:
    """Render performance review submission form backed by Review and submit_review()."""
    st.subheader("Submit Performance Review")
    if use_mock:
        st.caption("[DEMO] Reviews are stored in the in-memory demo store only (not persisted to MySQL).")
    else:
        st.caption(
            "Validates employee existence, hire date, Dim_Date bounds (2015-01-01 to 2035-12-31), "
            "rating ranges, and optional project foreign key in `employee_oltp.Reviews`."
        )

    with st.expander("Optional: Search Employee by Name"):
        name_query = st.text_input(
            "Find Employee ID by Name",
            placeholder="Type part of first or last name",
            key="sub_rev_emp_search",
        )
        if name_query.strip():
            try:
                matches = emp_mgr.list_employees(limit=10, offset=0, search=name_query.strip())
                if matches.empty:
                    st.info("No matching employees found.")
                else:
                    st.dataframe(
                        matches[["employee_id", "first_name", "last_name", "department_name", "hire_date"]],
                        use_container_width=True,
                        hide_index=True,
                    )
            except Exception as exc:
                st.error(f"Employee search failed: {sanitize_error_message(exc)}")

    default_emp_id = 9001 if use_mock else 1
    e_col, info_col = st.columns([1, 2])
    with e_col:
        employee_id = st.number_input(
            "Employee ID *", min_value=1, value=default_emp_id, step=1, key="sub_rev_emp_id"
        )

    emp_record = None
    try:
        emp_record = emp_mgr.get_employee_review_profile(int(employee_id))
    except Exception as exc:
        st.error(f"Unable to load Employee ID {int(employee_id)}: {sanitize_error_message(exc)}")

    with info_col:
        st.write("")
        if emp_record is not None:
            st.info(
                f"Employee: **{emp_record['first_name']} {emp_record['last_name']}** | "
                f"Department: `{emp_record['department_name']}` | Hire Date: `{emp_record['hire_date']}`"
            )
        else:
            st.warning(f"Employee ID {int(employee_id)} was not found.")

    proj_options: list[int] = [0, *project_ids]

    with st.form("submit_review_form", clear_on_submit=False):
        r1, r2 = st.columns(2)
        with r1:
            selected_proj_opt = st.selectbox(
                "Project Association (optional)",
                options=proj_options,
                index=0,
                format_func=lambda pid: "No Project (NULL)" if pid == 0 else project_labels.get(pid, str(pid)),
                key="sub_rev_proj",
            )
            review_date = st.date_input(
                "Review Date *",
                value=date.today(),
                min_value=date(1990, 1, 1),
                max_value=date(2045, 12, 31),
                key="sub_rev_date",
            )
            performance_rating = st.number_input(
                "Performance Rating (1-5) *", min_value=1, max_value=5, value=4, step=1, key="sub_rev_perf"
            )
        with r2:
            job_satisfaction = st.number_input(
                "Job Satisfaction (1-4) *", min_value=1, max_value=4, value=3, step=1, key="sub_rev_job_sat"
            )
            work_life_balance = st.number_input(
                "Work-Life Balance (1-4) *", min_value=1, max_value=4, value=3, step=1, key="sub_rev_wlb"
            )
            environment_satisfaction = st.number_input(
                "Environment Satisfaction (1-4) *",
                min_value=1,
                max_value=4,
                value=3,
                step=1,
                key="sub_rev_env_sat",
            )

        reviewer_comments = st.text_area(
            "Reviewer Comments (optional)",
            placeholder="Optional feedback notes...",
            key="sub_rev_comments",
        )
        submitted = st.form_submit_button("Submit Review", type="primary")

    if not submitted:
        return

    project_id = None if int(selected_proj_opt) == 0 else int(selected_proj_opt)
    try:
        review = Review(
            employee_id=int(employee_id),
            project_id=project_id,
            review_date=review_date,
            performance_rating=int(performance_rating),
            job_satisfaction=int(job_satisfaction),
            work_life_balance=int(work_life_balance),
            environment_satisfaction=int(environment_satisfaction),
            reviewer_comments=reviewer_comments,
        )
        new_id = rev_mgr.submit_review(review)
        proj_note = "No Project (NULL)" if project_id is None else f"Project ID {project_id}"
        if use_mock:
            st.success(
                f"[DEMO] Submitted Review ID {new_id} for Employee ID {int(employee_id)} "
                f"({proj_note}) — in-memory only, not persisted to MySQL."
            )
        else:
            st.success(
                f"Submitted Review ID {new_id} for Employee ID {int(employee_id)} "
                f"({proj_note}) in `employee_oltp.Reviews`."
            )
    except (ValueError, TypeError, DatabaseError) as exc:
        st.error(f"Could not submit review: {sanitize_error_message(exc)}")
    except Exception as exc:
        st.error(f"Unexpected error submitting review: {sanitize_error_message(exc)}")


def _render_detail_and_update_tab(
    rev_mgr: Any,
    project_ids: list[int],
    project_labels: dict[int, str],
    use_mock: bool,
    editable: bool,
) -> None:
    """Render review detail lookup and controlled update workflow (no deletion)."""
    st.subheader("Inspect Review" if not editable else "Inspect & Update Review")
    st.caption(
        "Review ID and Employee ID are read-only."
        if not editable
        else "Inspect individual review records and apply controlled edits. Review ID and Employee ID are read-only."
    )

    default_id = int(st.session_state.get("rev_detail_loaded_id") or 1)
    c_id, c_btn = st.columns([2, 1])
    with c_id:
        lookup_id = st.number_input("Review ID", min_value=1, value=default_id, step=1, key="rev_detail_lookup_id")
    with c_btn:
        st.write("")
        if st.button("Load Review", key="rev_detail_load_btn"):
            st.session_state["rev_detail_loaded_id"] = int(lookup_id)

    active_id = int(st.session_state.get("rev_detail_loaded_id", lookup_id))
    try:
        rev = rev_mgr.get_review(active_id)
    except Exception as exc:
        st.error(f"Error loading Review ID {active_id}: {sanitize_error_message(exc)}")
        return

    if rev is None:
        st.info(f"No performance review found with Review ID {active_id}.")
        return

    proj_display = (
        f"{rev.get('project_name') or 'Project'} (ID {rev['project_id']})"
        if rev.get("project_id") is not None
        else "No Project (NULL)"
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Performance Rating (1-5)", int(rev["performance_rating"]))
    m2.metric("Job Satisfaction (1-4)", int(rev["job_satisfaction"]))
    m3.metric("Work-Life Balance (1-4)", int(rev["work_life_balance"]))
    m4.metric("Environment Sat. (1-4)", int(rev["environment_satisfaction"]))

    st.markdown(
        f"- **Review ID:** `{rev['review_id']}`\n"
        f"- **Employee:** `{rev.get('employee_name', '')}` (ID `{rev['employee_id']}`)\n"
        f"- **Project:** `{proj_display}`\n"
        f"- **Review Date:** `{rev['review_date']}`\n"
        f"- **Comments:** {rev.get('reviewer_comments') or '_None_'}"
    )

    if not editable:
        return

    st.divider()
    st.markdown("#### Update Review")

    proj_options: list[int] = [0, *project_ids]
    current_proj_opt = int(rev["project_id"]) if rev.get("project_id") is not None else 0
    if current_proj_opt != 0 and current_proj_opt not in proj_options:
        proj_options.append(current_proj_opt)

    with st.form(f"update_review_form_{active_id}"):
        ro1, ro2 = st.columns(2)
        with ro1:
            st.text_input(
                "Review ID (Read-Only)", value=str(rev["review_id"]), disabled=True, key=f"upd_rev_ro_id_{active_id}"
            )
        with ro2:
            st.text_input(
                "Employee (Read-Only)",
                value=f"{rev.get('employee_name', '')} (ID {rev['employee_id']})",
                disabled=True,
                key=f"upd_rev_ro_emp_{active_id}",
            )

        u1, u2 = st.columns(2)
        with u1:
            new_proj_opt = st.selectbox(
                "Project Association",
                options=proj_options,
                index=proj_options.index(current_proj_opt),
                format_func=lambda pid: "No Project (NULL)" if pid == 0 else project_labels.get(pid, str(pid)),
                key=f"upd_rev_proj_{active_id}",
            )
            new_review_date = st.date_input(
                "Review Date",
                value=coerce_date(rev["review_date"], "review_date"),
                min_value=date(1990, 1, 1),
                max_value=date(2045, 12, 31),
                key=f"upd_rev_date_{active_id}",
            )
            new_perf = st.number_input(
                "Performance Rating (1-5)",
                min_value=1,
                max_value=5,
                value=int(rev["performance_rating"]),
                step=1,
                key=f"upd_rev_perf_{active_id}",
            )
        with u2:
            new_job_sat = st.number_input(
                "Job Satisfaction (1-4)",
                min_value=1,
                max_value=4,
                value=int(rev["job_satisfaction"]),
                step=1,
                key=f"upd_rev_job_{active_id}",
            )
            new_wlb = st.number_input(
                "Work-Life Balance (1-4)",
                min_value=1,
                max_value=4,
                value=int(rev["work_life_balance"]),
                step=1,
                key=f"upd_rev_wlb_{active_id}",
            )
            new_env_sat = st.number_input(
                "Environment Satisfaction (1-4)",
                min_value=1,
                max_value=4,
                value=int(rev["environment_satisfaction"]),
                step=1,
                key=f"upd_rev_env_{active_id}",
            )

        new_comments = st.text_area(
            "Reviewer Comments",
            value=str(rev.get("reviewer_comments") or ""),
            key=f"upd_rev_comments_{active_id}",
        )
        update_btn = st.form_submit_button("Save Review Updates", type="primary")

    if not update_btn:
        return

    new_proj_id = None if int(new_proj_opt) == 0 else int(new_proj_opt)
    try:
        updated = rev_mgr.update_review(
            active_id,
            project_id=new_proj_id,
            review_date=new_review_date,
            performance_rating=int(new_perf),
            job_satisfaction=int(new_job_sat),
            work_life_balance=int(new_wlb),
            environment_satisfaction=int(new_env_sat),
            reviewer_comments=new_comments,
        )
        if not updated:
            st.info("No review changes were recorded.")
        elif use_mock:
            st.success(f"[DEMO] Updated Review ID {active_id} in demonstration store (not persisted to MySQL).")
        else:
            st.success(f"Updated Review ID {active_id} in `employee_oltp.Reviews`.")
    except (ValueError, TypeError, DatabaseError) as exc:
        st.error(f"Could not update review: {sanitize_error_message(exc)}")
    except Exception as exc:
        st.error(f"Unexpected error updating review: {sanitize_error_message(exc)}")


def render_page() -> None:
    """Render the Performance Reviews multipage view."""
    inject_shell_styles()
    state = initialize_app_state()

    st.title("⭐ Performance Reviews")
    st.caption("Submit operational reviews, search review history with pagination, and inspect or update details.")
    render_mode_banner(state)

    if not require_page_access(state, "reviews.read", "Performance Reviews"):
        return

    if (
        not state.is_ready
        or state.review_manager is None
        or state.employee_manager is None
        or state.project_manager is None
    ):
        st.info(
            "Performance review workflows require initialized managers. Resolve the configuration/connection issue "
            "or enable `USE_MOCK=1`, then click **Refresh Connection** in the sidebar."
        )
        return

    rev_mgr = state.review_manager
    emp_mgr = state.employee_manager
    proj_mgr = state.project_manager

    try:
        project_ids, project_labels = _load_project_options(proj_mgr)
    except Exception as exc:
        st.error(f"Unable to load projects: {sanitize_error_message(exc)}")
        project_ids, project_labels = [], {}

    tab_specs = [
        ("Review Directory", "reviews.read", lambda: _render_directory_tab(
            rev_mgr, project_ids, project_labels, state.use_mock
        )),
        ("Submit Review", "reviews.submit", lambda: _render_submit_tab(
            rev_mgr, emp_mgr, project_ids, project_labels, state.use_mock
        )),
        ("Inspect Review" if not has_access(state, "reviews.write") else "Inspect & Update Review",
         "reviews.read",
         lambda: _render_detail_and_update_tab(
             rev_mgr, project_ids, project_labels, state.use_mock,
             editable=has_access(state, "reviews.write"),
         )),
    ]
    visible_tabs = [spec for spec in tab_specs if has_access(state, spec[1])]
    for tab, (_, _, renderer) in zip(st.tabs([spec[0] for spec in visible_tabs]), visible_tabs):
        with tab:
            renderer()


render_page()
