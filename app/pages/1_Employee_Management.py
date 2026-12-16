"""Employee Management page: directory, onboarding, profile updates, transfers, and SCD2 history."""

from __future__ import annotations

import sys
from datetime import date, datetime
from decimal import Decimal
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
    require_page_access,
    render_mode_banner,
    sanitize_error_message,
)
from src.db_manager import DatabaseError  # noqa: E402
from src.entities.employee import Employee  # noqa: E402
from src.managers.employee_manager import DepartmentChangeResult, SCD2SyncError  # noqa: E402

JOB_ROLE_OPTIONS: tuple[str, ...] = (
    "Healthcare Representative",
    "Human Resources",
    "Laboratory Technician",
    "Manager",
    "Manufacturing Director",
    "Research Director",
    "Research Scientist",
    "Sales Executive",
    "Sales Representative",
)
GENDER_OPTIONS: tuple[str, ...] = ("Female", "Male", "Not Specified")
MARITAL_OPTIONS: tuple[str, ...] = ("Single", "Married", "Divorced")


def _parse_optional_positive_int(raw_value: str, field_label: str) -> int | None:
    """Parse an optional positive integer input string, returning None when blank."""
    text = str(raw_value).strip()
    if not text:
        return None
    if not text.isdigit() or int(text) <= 0:
        raise ValueError(f"{field_label} must be a positive whole number when provided.")
    return int(text)


def _format_department_options(departments: list[dict[str, Any]]) -> tuple[list[int], dict[int, str]]:
    """Build ordered department IDs and display labels from list_departments()."""
    dept_ids = [int(d["department_id"]) for d in departments]
    dept_labels = {
        int(d["department_id"]): f"{d['department_name']} (ID {d['department_id']})"
        for d in departments
    }
    return dept_ids, dept_labels


def _render_directory_tab(emp_mgr: Any, departments: list[dict[str, Any]], use_mock: bool) -> None:
    """Render searchable, department-filtered, paginated employee directory."""
    st.subheader("Employee Directory & Search")
    if use_mock:
        st.caption("[DEMO] Displaying in-memory demonstration employees only.")
    else:
        st.caption("Showing paginated records from `employee_oltp.Employees` (never fetches all 100k rows at once).")

    dept_ids, dept_labels = _format_department_options(departments)
    dept_filter_options: list[int | None] = [None, *dept_ids]

    col_search, col_dept, col_limit = st.columns([2, 2, 1])
    with col_search:
        search_query = st.text_input(
            "Search by Employee ID or Name",
            placeholder="e.g. 35 or Carter",
            key="emp_dir_search",
        )
    with col_dept:
        selected_dept = st.selectbox(
            "Filter by Department",
            options=dept_filter_options,
            format_func=lambda d: "All Departments" if d is None else dept_labels.get(d, str(d)),
            key="emp_dir_dept",
        )
    with col_limit:
        page_size = st.selectbox("Rows per page", options=[25, 50, 100], index=0, key="emp_dir_limit")

    filter_sig = (search_query.strip(), selected_dept, int(page_size))
    if st.session_state.get("emp_dir_filter_sig") != filter_sig:
        st.session_state["emp_dir_filter_sig"] = filter_sig
        st.session_state["emp_dir_page"] = 1

    page_num = int(st.session_state.get("emp_dir_page", 1))
    offset = (page_num - 1) * int(page_size)

    try:
        df = emp_mgr.list_employees(
            department_id=selected_dept,
            limit=int(page_size),
            offset=offset,
            search=search_query.strip() or None,
        )
    except Exception as exc:
        st.error(f"Failed to load employee directory: {sanitize_error_message(exc)}")
        return

    nav_left, nav_mid, nav_right = st.columns([1, 2, 1])
    with nav_left:
        if st.button("Previous Page", disabled=page_num <= 1, key="emp_dir_prev"):
            st.session_state["emp_dir_page"] = max(1, page_num - 1)
            st.rerun()
    with nav_mid:
        st.caption(f"Page {page_num} | Showing up to {page_size} rows starting at offset {offset}")
    with nav_right:
        has_more_guess = len(df) == int(page_size)
        if st.button("Next Page", disabled=not has_more_guess, key="emp_dir_next"):
            st.session_state["emp_dir_page"] = page_num + 1
            st.rerun()

    if df.empty:
        st.info("No employees match the current search or department filter.")
        return

    st.dataframe(df, use_container_width=True, hide_index=True)

    with st.expander("Inspect Full Employee Profile"):
        listed_ids = [int(x) for x in df["employee_id"].tolist()]
        inspect_id = st.selectbox("Select Employee ID from current page", options=listed_ids, key="emp_dir_inspect_id")
        try:
            detail = emp_mgr.get_employee(int(inspect_id))
        except Exception as exc:
            st.error(f"Unable to load employee profile: {sanitize_error_message(exc)}")
            detail = None
        if detail:
            safe_detail = {
                k: (
                    float(v)
                    if isinstance(v, Decimal)
                    else (v.isoformat() if isinstance(v, (date, datetime)) else v)
                )
                for k, v in detail.items()
            }
            st.json(safe_detail)


def _render_onboarding_tab(emp_mgr: Any, departments: list[dict[str, Any]], use_mock: bool) -> None:
    """Render validated employee onboarding form backed by EmployeeManager.add_employee()."""
    st.subheader("Onboard New Employee")
    if use_mock:
        st.caption("[DEMO] New employees are stored in memory for this session only (not written to MySQL).")
    else:
        st.caption("Inserts a validated employee into `employee_oltp.Employees` and initializes their SCD2 version.")

    if not departments:
        st.warning("No departments found. Cannot onboard employees without a valid department.")
        return

    dept_ids, dept_labels = _format_department_options(departments)

    with st.form("onboard_employee_form", clear_on_submit=False):
        c1, c2, c3 = st.columns(3)
        with c1:
            first_name = st.text_input("First Name *", key="onb_first_name")
            last_name = st.text_input("Last Name *", key="onb_last_name")
            department_id = st.selectbox(
                "Department *",
                options=dept_ids,
                format_func=lambda d: dept_labels.get(d, str(d)),
                key="onb_dept",
            )
            job_role = st.selectbox("Job Role *", options=JOB_ROLE_OPTIONS, key="onb_role")
            job_level = st.number_input("Job Level (1-5) *", min_value=1, max_value=5, value=2, step=1, key="onb_level")
        with c2:
            monthly_income = st.number_input(
                "Monthly Income ($) *", min_value=1.0, value=5500.0, step=100.0, key="onb_income"
            )
            hire_date = st.date_input("Hire Date *", value=date.today(), key="onb_hire_date")
            years_at_company = st.number_input(
                "Years at Company", min_value=0, max_value=60, value=0, step=1, key="onb_years"
            )
            age = st.number_input("Age (18-100) *", min_value=18, max_value=100, value=30, step=1, key="onb_age")
            education = st.number_input(
                "Education Level (1-5)", min_value=1, max_value=5, value=3, step=1, key="onb_edu"
            )
        with c3:
            gender = st.selectbox("Gender", options=GENDER_OPTIONS, key="onb_gender")
            marital_status = st.selectbox("Marital Status", options=MARITAL_OPTIONS, key="onb_marital")
            attrition = st.selectbox("Attrition", options=("N", "Y"), index=0, key="onb_attrition")
            overtime = st.selectbox("Overtime", options=("N", "Y"), index=0, key="onb_overtime")
            custom_emp_id_raw = st.text_input(
                "Custom Employee ID (optional)",
                placeholder="Leave blank to auto-assign",
                key="onb_custom_id",
            )
            manager_id_raw = st.text_input(
                "Manager ID (optional)",
                placeholder="Leave blank if none",
                key="onb_manager_id",
            )

        submitted = st.form_submit_button("Onboard Employee", type="primary")

    if not submitted:
        return

    try:
        emp_id = _parse_optional_positive_int(custom_emp_id_raw, "Custom Employee ID")
        manager_id = _parse_optional_positive_int(manager_id_raw, "Manager ID")
        employee = Employee(
            employee_id=emp_id,
            first_name=first_name,
            last_name=last_name,
            department_id=int(department_id),
            job_role=job_role,
            job_level=int(job_level),
            monthly_income=float(monthly_income),
            hire_date=hire_date,
            age=int(age),
            gender=gender,
            marital_status=marital_status,
            education=int(education),
            years_at_company=int(years_at_company),
            attrition=attrition,
            overtime=overtime,
            manager_id=manager_id,
        )
        new_id = emp_mgr.add_employee(employee, sync_dwh=True)
        if use_mock:
            st.success(f"[DEMO] Employee added to demonstration store with Employee ID {new_id} (not persisted to MySQL).")
        else:
            st.success(
                f"Employee onboarded in OLTP (`employee_id={new_id}`) and initial SCD2 row synced to `Dim_Employee`."
            )
    except SCD2SyncError as exc:
        st.success(f"OLTP Insert Succeeded: Employee ID {exc.employee_id} was saved to `employee_oltp.Employees`.")
        st.error(
            f"DWH SCD2 Sync Failed: {sanitize_error_message(exc)}. "
            "The OLTP employee remains saved; re-sync the dimension before analytics use."
        )
    except (ValueError, TypeError, DatabaseError) as exc:
        st.error(f"Could not onboard employee: {sanitize_error_message(exc)}")
    except Exception as exc:
        st.error(f"Unexpected error while onboarding employee: {sanitize_error_message(exc)}")


def _render_update_tab(emp_mgr: Any, use_mock: bool) -> None:
    """Render ordinary employee attribute update form (Employee ID & Department read-only)."""
    st.subheader("Update Employee Attributes")
    st.caption(
        "Employee ID is read-only. Department transfers (and coordinated role/salary history updates) "
        "must be performed in the **Department & SCD2 History** tab."
    )

    default_id = int(st.session_state.get("emp_update_loaded_id") or (9001 if use_mock else 1))
    col_id, col_btn = st.columns([2, 1])
    with col_id:
        lookup_id = st.number_input("Employee ID to Edit", min_value=1, value=default_id, step=1, key="upd_lookup_id")
    with col_btn:
        st.write("")
        if st.button("Load Employee", key="upd_load_btn"):
            st.session_state["emp_update_loaded_id"] = int(lookup_id)

    active_id = int(st.session_state.get("emp_update_loaded_id", lookup_id))
    try:
        emp = emp_mgr.get_employee(active_id)
    except Exception as exc:
        st.error(f"Error loading employee {active_id}: {sanitize_error_message(exc)}")
        return

    if emp is None:
        st.info(f"No employee found with Employee ID {active_id}.")
        return

    role_options = list(JOB_ROLE_OPTIONS)
    if emp["job_role"] not in role_options:
        role_options.insert(0, str(emp["job_role"]))
    gender_options = list(GENDER_OPTIONS)
    if emp["gender"] not in gender_options:
        gender_options.insert(0, str(emp["gender"]))
    marital_options = list(MARITAL_OPTIONS)
    if emp["marital_status"] not in marital_options:
        marital_options.insert(0, str(emp["marital_status"]))

    with st.form(f"update_employee_form_{active_id}"):
        ro1, ro2 = st.columns(2)
        with ro1:
            st.text_input(
                "Employee ID (Read-Only)",
                value=str(emp["employee_id"]),
                disabled=True,
                key=f"upd_ro_id_{active_id}",
            )
        with ro2:
            st.text_input(
                "Current Department (Change in Department Tab)",
                value=f"{emp['department_name']} (ID {emp['department_id']})",
                disabled=True,
                key=f"upd_ro_dept_{active_id}",
            )

        u1, u2, u3 = st.columns(3)
        with u1:
            first_name = st.text_input("First Name", value=str(emp["first_name"]), key=f"upd_first_{active_id}")
            last_name = st.text_input("Last Name", value=str(emp["last_name"]), key=f"upd_last_{active_id}")
            job_role = st.selectbox(
                "Job Role",
                options=role_options,
                index=role_options.index(str(emp["job_role"])),
                key=f"upd_role_{active_id}",
            )
            job_level = st.number_input(
                "Job Level (1-5)",
                min_value=1,
                max_value=5,
                value=int(emp["job_level"]),
                step=1,
                key=f"upd_level_{active_id}",
            )
        with u2:
            monthly_income = st.number_input(
                "Monthly Income ($)",
                min_value=1.0,
                value=float(emp["monthly_income"]),
                step=100.0,
                key=f"upd_income_{active_id}",
            )
            age = st.number_input(
                "Age (18-100)", min_value=18, max_value=100, value=int(emp["age"]), step=1, key=f"upd_age_{active_id}"
            )
            education = st.number_input(
                "Education (1-5)",
                min_value=1,
                max_value=5,
                value=int(emp["education"]),
                step=1,
                key=f"upd_edu_{active_id}",
            )
            years_at_company = st.number_input(
                "Years at Company",
                min_value=0,
                max_value=60,
                value=int(emp["years_at_company"]),
                step=1,
                key=f"upd_years_{active_id}",
            )
        with u3:
            gender = st.selectbox(
                "Gender",
                options=gender_options,
                index=gender_options.index(str(emp["gender"])),
                key=f"upd_gender_{active_id}",
            )
            marital_status = st.selectbox(
                "Marital Status",
                options=marital_options,
                index=marital_options.index(str(emp["marital_status"])),
                key=f"upd_marital_{active_id}",
            )
            attrition = st.selectbox(
                "Attrition",
                options=("N", "Y"),
                index=0 if emp["attrition"] == "N" else 1,
                key=f"upd_attrition_{active_id}",
            )
            overtime = st.selectbox(
                "Overtime",
                options=("N", "Y"),
                index=0 if emp["overtime"] == "N" else 1,
                key=f"upd_overtime_{active_id}",
            )
            manager_id_raw = st.text_input(
                "Manager ID (optional)",
                value="" if emp.get("manager_id") is None else str(emp["manager_id"]),
                key=f"upd_mgr_{active_id}",
            )

        save_btn = st.form_submit_button("Save Attribute Updates", type="primary")

    if not save_btn:
        return

    try:
        parsed_mgr_id = _parse_optional_positive_int(manager_id_raw, "Manager ID")
        candidate_fields = {
            "first_name": first_name.strip(),
            "last_name": last_name.strip(),
            "job_role": job_role,
            "job_level": int(job_level),
            "monthly_income": float(monthly_income),
            "age": int(age),
            "gender": gender,
            "marital_status": marital_status,
            "education": int(education),
            "years_at_company": int(years_at_company),
            "attrition": attrition,
            "overtime": overtime,
            "manager_id": parsed_mgr_id,
        }
        # Validate merged fields using Employee entity before sending updates
        Employee(
            employee_id=int(emp["employee_id"]),
            department_id=int(emp["department_id"]),
            hire_date=emp["hire_date"],
            **candidate_fields,
        )
        updated = emp_mgr.update_employee(int(emp["employee_id"]), sync_dwh=True, **candidate_fields)
        if not updated:
            st.info("No attribute changes were detected.")
        elif use_mock:
            st.success(f"[DEMO] Updated Employee ID {emp['employee_id']} in demonstration store (not persisted to MySQL).")
        else:
            st.success(
                f"Updated Employee ID {emp['employee_id']} in `employee_oltp.Employees` "
                "(and synchronized SCD2 if tracked attributes changed)."
            )
    except SCD2SyncError as exc:
        st.success(f"OLTP Update Succeeded: Employee ID {exc.employee_id} updates were committed to OLTP.")
        st.error(
            f"DWH SCD2 Sync Failed: {sanitize_error_message(exc)}. "
            "OLTP changes remain saved, but `Dim_Employee` is not yet updated."
        )
    except (ValueError, TypeError, DatabaseError) as exc:
        st.error(f"Could not update employee: {sanitize_error_message(exc)}")
    except Exception as exc:
        st.error(f"Unexpected error while updating employee: {sanitize_error_message(exc)}")


def _render_department_and_scd2_tab(
    emp_mgr: Any,
    departments: list[dict[str, Any]],
    use_mock: bool,
) -> None:
    """Render dedicated department transfer workflow and Dim_Employee SCD2 history viewer."""
    st.subheader("Department Transfer & SCD Type 2 History")
    st.info(
        "Recording a department change preserves the employee's previous supported state "
        "(`department_id`, `job_role`, `job_level`, `monthly_income`, `effective_date`) in "
        "`employee_oltp.Employee_History`, updates `employee_oltp.Employees`, and invokes "
        "`sp_scd2_dim_employee_single` to maintain `employee_dwh.Dim_Employee`.",
        icon="ℹ️",
    )

    default_id = int(st.session_state.get("emp_scd_loaded_id") or (9001 if use_mock else 35))
    col_id, col_btn = st.columns([2, 1])
    with col_id:
        target_id = st.number_input("Employee ID", min_value=1, value=default_id, step=1, key="scd_lookup_id")
    with col_btn:
        st.write("")
        if st.button("Load Employee & History", key="scd_load_btn"):
            st.session_state["emp_scd_loaded_id"] = int(target_id)

    active_id = int(st.session_state.get("emp_scd_loaded_id", target_id))
    try:
        emp = emp_mgr.get_employee(active_id)
    except Exception as exc:
        st.error(f"Error loading employee {active_id}: {sanitize_error_message(exc)}")
        return

    if emp is None:
        st.info(f"No employee found with Employee ID {active_id}.")
        return

    st.markdown(
        f"**Selected Employee:** `{emp['first_name']} {emp['last_name']}` (ID `{emp['employee_id']}`) — "
        f"**Current Department:** `{emp['department_name']}` (ID `{emp['department_id']}`)"
    )

    if not departments:
        st.warning("Department list unavailable; cannot submit department transfer.")
    else:
        dept_ids, dept_labels = _format_department_options(departments)
        current_dept_idx = dept_ids.index(int(emp["department_id"])) if int(emp["department_id"]) in dept_ids else 0
        role_options = list(JOB_ROLE_OPTIONS)
        if emp["job_role"] not in role_options:
            role_options.insert(0, str(emp["job_role"]))

        with st.form(f"dept_change_form_{active_id}"):
            d1, d2, d3 = st.columns(3)
            with d1:
                new_dept_id = st.selectbox(
                    "New Department",
                    options=dept_ids,
                    index=current_dept_idx,
                    format_func=lambda d: dept_labels.get(d, str(d)),
                    key=f"scd_new_dept_{active_id}",
                )
                effective_date = st.date_input("Effective Date", value=date.today(), key=f"scd_eff_date_{active_id}")
            with d2:
                new_role = st.selectbox(
                    "Job Role",
                    options=role_options,
                    index=role_options.index(str(emp["job_role"])),
                    key=f"scd_new_role_{active_id}",
                )
                new_level = st.number_input(
                    "Job Level (1-5)",
                    min_value=1,
                    max_value=5,
                    value=int(emp["job_level"]),
                    step=1,
                    key=f"scd_new_level_{active_id}",
                )
            with d3:
                new_salary = st.number_input(
                    "Monthly Income ($)",
                    min_value=1.0,
                    value=float(emp["monthly_income"]),
                    step=100.0,
                    key=f"scd_new_salary_{active_id}",
                )

            transfer_btn = st.form_submit_button("Apply Department Change", type="primary")

        if transfer_btn:
            try:
                result: DepartmentChangeResult = emp_mgr.update_employee_department(
                    employee_id=int(emp["employee_id"]),
                    new_department_id=int(new_dept_id),
                    new_job_role=new_role,
                    new_salary=float(new_salary),
                    new_job_level=int(new_level),
                    effective_date=effective_date,
                    return_details=True,
                )
                if not result.updated:
                    st.info("No department, role, level, or salary change was submitted.")
                elif use_mock:
                    st.success(
                        f"[DEMO] In-memory OLTP history and employee updated for Employee ID {emp['employee_id']} "
                        "(not persisted to MySQL)."
                    )
                    st.success("[DEMO] In-memory SCD Type 2 timeline updated.")
                else:
                    if result.oltp_committed:
                        st.success(
                            "OLTP Update Succeeded (Committed): Previous career state recorded in "
                            "`employee_oltp.Employee_History` and `employee_oltp.Employees` updated."
                        )
                    if result.dwh_synced:
                        st.success(
                            "DWH Synchronization Succeeded: `employee_dwh.Dim_Employee` updated via "
                            "`sp_scd2_dim_employee_single`."
                        )
                    else:
                        safe_err = sanitize_error_message(RuntimeError(result.error_message or "Unknown DWH error"))
                        st.error(
                            f"DWH Synchronization Failed: `sp_scd2_dim_employee_single` raised an error ({safe_err}). "
                            "Note: the OLTP Employee_History and Employees change remains committed."
                        )
            except (ValueError, TypeError, DatabaseError) as exc:
                st.error(
                    f"OLTP Department Change Failed (Rolled Back): {sanitize_error_message(exc)}"
                )
            except Exception as exc:
                st.error(
                    f"Unexpected error during department change: {sanitize_error_message(exc)}"
                )

    st.divider()
    st.subheader(f"SCD Type 2 Dimension History (`Dim_Employee` — Employee ID {active_id})")
    st.caption(
        "Historical versions (`is_current = 0`) retain `NULL` for attrition and overtime because "
        "`Employee_History` does not store historical attrition/overtime values."
    )
    try:
        scd_df = emp_mgr.get_employee_scd_history(active_id)
    except Exception as exc:
        st.error(f"Failed to retrieve SCD2 history: {sanitize_error_message(exc)}")
        return

    if scd_df.empty:
        st.info(f"No SCD Type 2 versions found in `Dim_Employee` for Employee ID {active_id}.")
        return

    st.dataframe(scd_df, use_container_width=True, hide_index=True)


def render_page() -> None:
    """Render the Employee Management multipage view."""
    inject_shell_styles()
    state = initialize_app_state()

    st.title("👤 Employee Management")
    st.caption("Onboard employees, search the directory, update profiles, and manage SCD Type 2 department transfers.")
    render_mode_banner(state)

    if not require_page_access(state, "employees.directory.read", "Employee Management"):
        return

    if not state.is_ready or state.employee_manager is None:
        st.info(
            "Employee workflows require initialized managers. Resolve the configuration/connection issue "
            "or enable `USE_MOCK=1`, then click **Refresh Connection** in the sidebar."
        )
        return

    emp_mgr = state.employee_manager
    try:
        departments = emp_mgr.list_departments()
    except Exception as exc:
        st.error(f"Unable to load departments: {sanitize_error_message(exc)}")
        departments = []

    tab_specs = [
        ("Directory & Search", "employees.directory.read", lambda: _render_directory_tab(
            emp_mgr, departments, state.use_mock
        )),
        ("Onboard Employee", "employees.write", lambda: _render_onboarding_tab(
            emp_mgr, departments, state.use_mock
        )),
        ("Update Employee", "employees.write", lambda: _render_update_tab(emp_mgr, state.use_mock)),
        ("Department & SCD2 History", "employees.write", lambda: _render_department_and_scd2_tab(
            emp_mgr, departments, state.use_mock
        )),
    ]
    visible_tabs = [spec for spec in tab_specs if has_access(state, spec[1])]
    for tab, (_, _, renderer) in zip(st.tabs([spec[0] for spec in visible_tabs]), visible_tabs):
        with tab:
            renderer()


render_page()
