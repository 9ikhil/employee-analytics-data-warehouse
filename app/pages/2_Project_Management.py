"""Project Management page: directory, creation, updates, employee assignments, and allocation directory."""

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
from src.entities._helpers import CLOSED_PROJECT_STATUSES, OPEN_END_DATE, coerce_date  # noqa: E402
from src.entities.project import Project  # noqa: E402

PROJECT_STATUS_OPTIONS: tuple[str, ...] = ("Planned", "Active", "On Hold", "Completed", "Cancelled")


def _parse_optional_positive_int(raw_value: str, field_label: str) -> int | None:
    """Parse an optional positive integer text input, returning None when blank."""
    text = str(raw_value).strip()
    if not text:
        return None
    if not text.isdigit() or int(text) <= 0:
        raise ValueError(f"{field_label} must be a positive whole number when provided.")
    return int(text)


def _format_department_options(departments: list[dict[str, Any]]) -> tuple[list[int], dict[int, str]]:
    dept_ids = [int(d["department_id"]) for d in departments]
    dept_labels = {
        int(d["department_id"]): f"{d['department_name']} (ID {d['department_id']})"
        for d in departments
    }
    return dept_ids, dept_labels


def calculate_overlapping_allocation(
    existing_assignments: pd.DataFrame,
    proposed_start: date,
    proposed_end: date | None,
) -> float:
    """Sum allocation_pct for non-closed existing assignments overlapping the proposed window."""
    if existing_assignments.empty:
        return 0.0
    prop_end = proposed_end if proposed_end is not None else OPEN_END_DATE
    total = 0.0
    for _, row in existing_assignments.iterrows():
        status = str(row.get("project_status", "")).strip()
        if status in CLOSED_PROJECT_STATUSES:
            continue
        ex_start = coerce_date(row["assigned_date"], "assigned_date")
        raw_end = row.get("end_date")
        ex_end = (
            coerce_date(raw_end, "end_date")
            if raw_end is not None and not pd.isna(raw_end)
            else OPEN_END_DATE
        )
        if proposed_start <= ex_end and ex_start <= prop_end:
            total += float(row["allocation_pct"])
    return total


def _render_directory_tab(proj_mgr: Any, departments: list[dict[str, Any]], use_mock: bool) -> None:
    """Render searchable, filterable, paginated project directory."""
    st.subheader("Project Directory")
    if use_mock:
        st.caption("[DEMO] Displaying in-memory demonstration projects only.")
    else:
        st.caption("Browse operational projects from `employee_oltp.Projects` with assignment counts.")

    dept_ids, dept_labels = _format_department_options(departments)
    dept_options: list[int | None] = [None, *dept_ids]
    status_options: list[str | None] = [None, *PROJECT_STATUS_OPTIONS]

    c1, c2, c3, c4 = st.columns([2, 2, 1.5, 1])
    with c1:
        search_query = st.text_input(
            "Search by Project ID or Name",
            placeholder="e.g. 901 or Analytics",
            key="proj_dir_search",
        )
    with c2:
        selected_dept = st.selectbox(
            "Filter by Department",
            options=dept_options,
            format_func=lambda d: "All Departments" if d is None else dept_labels.get(d, str(d)),
            key="proj_dir_dept",
        )
    with c3:
        selected_status = st.selectbox(
            "Filter by Status",
            options=status_options,
            format_func=lambda s: "All Statuses" if s is None else s,
            key="proj_dir_status",
        )
    with c4:
        page_size = st.selectbox("Rows per page", options=[25, 50, 100], index=0, key="proj_dir_limit")

    filter_sig = (search_query.strip(), selected_dept, selected_status, int(page_size))
    if st.session_state.get("proj_dir_filter_sig") != filter_sig:
        st.session_state["proj_dir_filter_sig"] = filter_sig
        st.session_state["proj_dir_page"] = 1

    page_num = int(st.session_state.get("proj_dir_page", 1))
    offset = (page_num - 1) * int(page_size)

    try:
        df = proj_mgr.list_projects(
            department_id=selected_dept,
            status=selected_status,
            limit=int(page_size),
            offset=offset,
            search=search_query.strip() or None,
        )
    except Exception as exc:
        st.error(f"Failed to load project directory: {sanitize_error_message(exc)}")
        return

    nav_l, nav_m, nav_r = st.columns([1, 2, 1])
    with nav_l:
        if st.button("Previous Page", disabled=page_num <= 1, key="proj_dir_prev"):
            st.session_state["proj_dir_page"] = max(1, page_num - 1)
            st.rerun()
    with nav_m:
        st.caption(f"Page {page_num} | Showing up to {page_size} rows starting at offset {offset}")
    with nav_r:
        if st.button("Next Page", disabled=len(df) < int(page_size), key="proj_dir_next"):
            st.session_state["proj_dir_page"] = page_num + 1
            st.rerun()

    if df.empty:
        st.info("No projects match the current filters.")
        return

    display_cols = [
        col
        for col in (
            "project_id",
            "project_name",
            "department_name",
            "status",
            "start_date",
            "end_date",
            "budget",
            "assigned_count",
        )
        if col in df.columns
    ]
    st.dataframe(df[display_cols], use_container_width=True, hide_index=True)


def _render_create_tab(proj_mgr: Any, departments: list[dict[str, Any]], use_mock: bool) -> None:
    """Render validated project creation form backed by Project and create_project()."""
    st.subheader("Create New Project")
    if use_mock:
        st.caption("[DEMO] Created projects are stored in memory only (not persisted to MySQL).")
    else:
        st.caption("Creates a new project in `employee_oltp.Projects` (Project ID is auto-assigned).")

    if not departments:
        st.warning("No departments found. Cannot create a project without a department.")
        return

    dept_ids, dept_labels = _format_department_options(departments)
    has_end_date = st.checkbox("Include Project End Date", value=False, key="create_proj_has_end")

    with st.form("create_project_form", clear_on_submit=False):
        c1, c2 = st.columns(2)
        with c1:
            project_name = st.text_input("Project Name *", key="create_proj_name")
            department_id = st.selectbox(
                "Department *",
                options=dept_ids,
                format_func=lambda d: dept_labels.get(d, str(d)),
                key="create_proj_dept",
            )
            status = st.selectbox("Status *", options=PROJECT_STATUS_OPTIONS, index=1, key="create_proj_status")
        with c2:
            budget = st.number_input(
                "Budget ($) *", min_value=0.0, value=50000.0, step=1000.0, key="create_proj_budget"
            )
            start_date = st.date_input("Start Date *", value=date.today(), key="create_proj_start")
            end_date_val = st.date_input(
                "End Date",
                value=date.today(),
                disabled=not has_end_date,
                key="create_proj_end",
            )

        submitted = st.form_submit_button("Create Project", type="primary")

    if not submitted:
        return

    try:
        project = Project(
            project_name=project_name,
            department_id=int(department_id),
            start_date=start_date,
            end_date=end_date_val if has_end_date else None,
            status=status,
            budget=float(budget),
        )
        new_id = proj_mgr.create_project(project)
        if use_mock:
            st.success(f"[DEMO] Project created in demonstration store with Project ID {new_id} (not persisted to MySQL).")
        else:
            st.success(f"Project created in `employee_oltp.Projects` with Project ID {new_id}.")
    except (ValueError, TypeError, DatabaseError) as exc:
        st.error(f"Could not create project: {sanitize_error_message(exc)}")
    except Exception as exc:
        st.error(f"Unexpected error creating project: {sanitize_error_message(exc)}")


def _render_update_tab(proj_mgr: Any, departments: list[dict[str, Any]], use_mock: bool) -> None:
    """Render project edit form with read-only project_id via ProjectManager.update_project()."""
    st.subheader("Update Project")
    st.caption(
        "Project ID is read-only. Updating a project updates `employee_oltp.Projects` only and "
        "does not automatically alter existing employee assignments."
    )

    default_id = int(st.session_state.get("proj_update_loaded_id") or (901 if use_mock else 1))
    col_id, col_btn = st.columns([2, 1])
    with col_id:
        lookup_id = st.number_input("Project ID to Edit", min_value=1, value=default_id, step=1, key="upd_proj_lookup_id")
    with col_btn:
        st.write("")
        if st.button("Load Project", key="upd_proj_load_btn"):
            st.session_state["proj_update_loaded_id"] = int(lookup_id)

    active_id = int(st.session_state.get("proj_update_loaded_id", lookup_id))
    try:
        proj = proj_mgr.get_project(active_id)
    except Exception as exc:
        st.error(f"Error loading Project ID {active_id}: {sanitize_error_message(exc)}")
        return

    if proj is None:
        st.info(f"No project found with Project ID {active_id}.")
        return

    if not departments:
        st.warning("Department list unavailable; cannot edit project department.")
        return

    dept_ids, dept_labels = _format_department_options(departments)
    dept_idx = dept_ids.index(int(proj["department_id"])) if int(proj["department_id"]) in dept_ids else 0
    status_list = list(PROJECT_STATUS_OPTIONS)
    if proj["status"] not in status_list:
        status_list.insert(0, str(proj["status"]))

    existing_end = proj.get("end_date")
    has_end_date = st.checkbox(
        "Include Project End Date",
        value=existing_end is not None,
        key=f"upd_proj_has_end_{active_id}",
    )

    with st.form(f"update_project_form_{active_id}"):
        st.text_input(
            "Project ID (Read-Only)",
            value=str(proj["project_id"]),
            disabled=True,
            key=f"upd_proj_ro_id_{active_id}",
        )
        u1, u2 = st.columns(2)
        with u1:
            project_name = st.text_input(
                "Project Name *", value=str(proj["project_name"]), key=f"upd_proj_name_{active_id}"
            )
            department_id = st.selectbox(
                "Department *",
                options=dept_ids,
                index=dept_idx,
                format_func=lambda d: dept_labels.get(d, str(d)),
                key=f"upd_proj_dept_{active_id}",
            )
            status = st.selectbox(
                "Status *",
                options=status_list,
                index=status_list.index(str(proj["status"])),
                key=f"upd_proj_status_{active_id}",
            )
        with u2:
            budget = st.number_input(
                "Budget ($) *",
                min_value=0.0,
                value=float(proj["budget"]),
                step=1000.0,
                key=f"upd_proj_budget_{active_id}",
            )
            start_date = st.date_input(
                "Start Date *",
                value=coerce_date(proj["start_date"], "start_date"),
                key=f"upd_proj_start_{active_id}",
            )
            end_default = coerce_date(existing_end, "end_date") if existing_end is not None else date.today()
            end_date_val = st.date_input(
                "End Date",
                value=end_default,
                disabled=not has_end_date,
                key=f"upd_proj_end_{active_id}",
            )

        save_btn = st.form_submit_button("Save Project Updates", type="primary")

    if not save_btn:
        return

    try:
        updated = proj_mgr.update_project(
            active_id,
            project_name=project_name.strip(),
            department_id=int(department_id),
            start_date=start_date,
            end_date=end_date_val if has_end_date else None,
            status=status,
            budget=float(budget),
        )
        if not updated:
            st.info("No project updates were applied.")
        elif use_mock:
            st.success(f"[DEMO] Updated Project ID {active_id} in demonstration store (not persisted to MySQL).")
        else:
            st.success(f"Updated Project ID {active_id} in `employee_oltp.Projects`.")
    except (ValueError, TypeError, DatabaseError) as exc:
        st.error(f"Could not update project: {sanitize_error_message(exc)}")
    except Exception as exc:
        st.error(f"Unexpected error updating project: {sanitize_error_message(exc)}")


def _render_assign_tab(proj_mgr: Any, emp_mgr: Any, use_mock: bool) -> None:
    """Render employee-to-project assignment workflow with allocation warning and manager validation."""
    st.subheader("Assign Employee to Project")
    if use_mock:
        st.caption("[DEMO] Assignments are stored in the in-memory demo store only.")
    else:
        st.caption("Validates existence, hire date, project window, project status, and overlap in MySQL.")

    try:
        projects_df = proj_mgr.list_projects(limit=200, offset=0)
    except Exception as exc:
        st.error(f"Unable to load projects: {sanitize_error_message(exc)}")
        return

    default_emp_id = 9001 if use_mock else 1
    emp_col, info_col = st.columns([1, 2])
    with emp_col:
        employee_id = st.number_input(
            "Employee ID *", min_value=1, value=default_emp_id, step=1, key="assign_emp_id"
        )
    emp_record = None
    try:
        emp_record = emp_mgr.get_employee_assignment_profile(int(employee_id))
    except Exception as exc:
        st.error(f"Unable to inspect employee {employee_id}: {sanitize_error_message(exc)}")

    with info_col:
        st.write("")
        if emp_record is not None:
            st.info(
                f"Selected Employee: **{emp_record['first_name']} {emp_record['last_name']}** "
                f"(Dept: `{emp_record['department_name']}`, Hire Date: `{emp_record['hire_date']}`)"
            )
        else:
            st.warning(f"Employee ID {int(employee_id)} not found in directory.")

    # Display employee's existing project assignments BEFORE assignment
    st.markdown("#### Existing Assignments for Employee")
    existing_emp_df = pd.DataFrame()
    try:
        existing_emp_df = proj_mgr.get_project_assignments(
            project_id=None, employee_id=int(employee_id), limit=200
        )
    except Exception as exc:
        st.error(f"Could not fetch existing employee assignments: {sanitize_error_message(exc)}")

    if existing_emp_df.empty:
        st.info(f"Employee ID {int(employee_id)} currently has no recorded project assignments.")
    else:
        show_cols = [
            col
            for col in (
                "assignment_id",
                "project_id",
                "project_name",
                "project_status",
                "role_on_project",
                "allocation_pct",
                "assigned_date",
                "end_date",
            )
            if col in existing_emp_df.columns
        ]
        st.dataframe(existing_emp_df[show_cols], use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("#### Proposed Assignment Details")

    if projects_df.empty:
        st.warning("No projects available to assign.")
        return

    project_ids = [int(pid) for pid in projects_df["project_id"].tolist()]
    project_labels = {
        int(row["project_id"]): f"{row['project_name']} (ID {int(row['project_id'])} — {row['status']})"
        for _, row in projects_df.iterrows()
    }

    a1, a2, a3 = st.columns(3)
    with a1:
        project_id = st.selectbox(
            "Project *",
            options=project_ids,
            format_func=lambda pid: project_labels.get(pid, str(pid)),
            key="assign_proj_id",
        )
        role_on_project = st.text_input("Role on Project *", value="Project Contributor", key="assign_role")
    with a2:
        allocation_pct = st.number_input(
            "Allocation (%) *", min_value=1.0, max_value=100.0, value=25.0, step=5.0, key="assign_alloc_pct"
        )
        has_assign_end = st.checkbox("Include Assignment End Date", value=False, key="assign_has_end")
    with a3:
        assigned_date = st.date_input("Assigned Date *", value=date.today(), key="assign_start_date")
        assign_end_val = st.date_input(
            "Assignment End Date",
            value=date.today(),
            disabled=not has_assign_end,
            key="assign_end_date",
        )

    proposed_end = assign_end_val if has_assign_end else None
    current_active_alloc = calculate_overlapping_allocation(
        existing_emp_df, assigned_date, proposed_end
    )
    projected_total = current_active_alloc + float(allocation_pct)
    if projected_total > 100.0:
        st.warning(
            f"**Allocation Warning:** Existing active/overlapping allocation is **{current_active_alloc:.1f}%**. "
            f"Adding **{float(allocation_pct):.1f}%** raises total allocation to **{projected_total:.1f}%** (> 100%). "
            "This is a warning only and does not block submission.",
            icon="⚠️",
        )
    else:
        st.caption(
            f"Active/overlapping allocation: **{current_active_alloc:.1f}%** | "
            f"Projected total with proposed assignment: **{projected_total:.1f}%**"
        )

    if st.button("Assign Employee", type="primary", key="assign_submit_btn"):
        try:
            new_aid = proj_mgr.assign_employee(
                employee_id=int(employee_id),
                project_id=int(project_id),
                role=role_on_project,
                allocation_pct=float(allocation_pct),
                assigned_date=assigned_date,
                end_date=proposed_end,
            )
            if use_mock:
                st.success(
                    f"[DEMO] Assignment created (ID {new_aid}) for Employee ID {int(employee_id)} "
                    f"on Project ID {int(project_id)} (not persisted to MySQL)."
                )
            else:
                st.success(
                    f"Assigned Employee ID {int(employee_id)} to Project ID {int(project_id)} "
                    f"(assignment_id={new_aid})."
                )
        except (ValueError, TypeError, DatabaseError) as exc:
            st.error(f"Assignment rejected: {sanitize_error_message(exc)}")
        except Exception as exc:
            st.error(f"Unexpected error creating assignment: {sanitize_error_message(exc)}")


def _render_assignments_directory_tab(proj_mgr: Any, use_mock: bool) -> None:
    """Render read-only assignment directory filtered by project and/or employee."""
    st.subheader("Assignment Directory")
    if use_mock:
        st.caption("[DEMO] Showing in-memory project assignments only.")
    else:
        st.caption("Inspect project staffing from `employee_oltp.Assignments` (filtered by project and/or employee).")

    try:
        projects_df = proj_mgr.list_projects(limit=200, offset=0)
    except Exception as exc:
        st.error(f"Unable to load project filter options: {sanitize_error_message(exc)}")
        return

    project_ids: list[int] = [0, *[int(pid) for pid in projects_df["project_id"].tolist()]]
    project_labels = {
        int(row["project_id"]): f"{row['project_name']} (ID {int(row['project_id'])})"
        for _, row in projects_df.iterrows()
    }

    f1, f2, f3 = st.columns([2, 1.5, 1])
    with f1:
        selected_proj_opt = st.selectbox(
            "Filter by Project",
            options=project_ids,
            index=0,
            format_func=lambda pid: "All Projects" if pid == 0 else project_labels.get(pid, str(pid)),
            key="assign_dir_proj",
        )
        filter_project_id = None if int(selected_proj_opt) == 0 else int(selected_proj_opt)
    with f2:
        emp_filter_raw = st.text_input(
            "Filter by Employee ID (optional)",
            placeholder="e.g. 9001 or leave blank",
            key="assign_dir_emp",
        )
    with f3:
        row_limit = st.selectbox("Row Limit", options=[50, 100, 200], index=0, key="assign_dir_limit")

    try:
        filter_emp_id = _parse_optional_positive_int(emp_filter_raw, "Employee ID filter")
        df = proj_mgr.get_project_assignments(
            project_id=filter_project_id,
            employee_id=filter_emp_id,
            limit=int(row_limit),
        )
    except ValueError as exc:
        st.error(sanitize_error_message(exc))
        return
    except Exception as exc:
        st.error(f"Failed to load assignments: {sanitize_error_message(exc)}")
        return

    if df.empty:
        st.info("No assignments match the selected project or employee filter.")
        return

    display_cols = [
        col
        for col in (
            "assignment_id",
            "project_id",
            "project_name",
            "employee_id",
            "full_name",
            "role_on_project",
            "allocation_pct",
            "assigned_date",
            "end_date",
        )
        if col in df.columns
    ]
    st.dataframe(df[display_cols], use_container_width=True, hide_index=True)


def render_page() -> None:
    """Render the Project Management multipage view."""
    inject_shell_styles()
    state = initialize_app_state()

    st.title("📁 Project Management")
    st.caption("Manage projects, schedules, budgets, and validated employee-to-project allocations.")
    render_mode_banner(state)

    if not require_page_access(state, "projects.read", "Project Management"):
        return

    if not state.is_ready or state.project_manager is None or state.employee_manager is None:
        st.info(
            "Project workflows require initialized managers. Resolve the configuration/connection issue "
            "or enable `USE_MOCK=1`, then click **Refresh Connection** in the sidebar."
        )
        return

    proj_mgr = state.project_manager
    emp_mgr = state.employee_manager
    try:
        departments = emp_mgr.list_departments()
    except Exception as exc:
        st.error(f"Unable to load departments: {sanitize_error_message(exc)}")
        departments = []

    tab_specs = [
        ("Project Directory", "projects.read", lambda: _render_directory_tab(
            proj_mgr, departments, state.use_mock
        )),
        ("Create Project", "projects.write", lambda: _render_create_tab(
            proj_mgr, departments, state.use_mock
        )),
        ("Update Project", "projects.write", lambda: _render_update_tab(
            proj_mgr, departments, state.use_mock
        )),
        ("Assign Employee", "projects.write", lambda: _render_assign_tab(
            proj_mgr, emp_mgr, state.use_mock
        )),
        ("Assignment Directory", "projects.read", lambda: _render_assignments_directory_tab(
            proj_mgr, state.use_mock
        )),
    ]
    visible_tabs = [spec for spec in tab_specs if has_access(state, spec[1])]
    for tab, (_, _, renderer) in zip(st.tabs([spec[0] for spec in visible_tabs]), visible_tabs):
        with tab:
            renderer()


render_page()
