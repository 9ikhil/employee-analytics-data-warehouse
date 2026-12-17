"""Tests for Milestone 5 Step 3: Project Management UI, assignments, and allocation warnings."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from app import shell
from src.config import ConfigurationError, DatabaseConfig, load_config
from src.db_manager import DatabaseConnection
from src.entities.employee import Employee
from auth_support import TEST_ADMIN_USER, bind_test_user, login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


def test_project_manager_search_and_employee_assignment_filter_sql() -> None:
    DatabaseConnection.reset_instance()
    db = DatabaseConnection.get_instance(
        DatabaseConfig(host="localhost", port=3306, user="u", password="p", use_mock=False)
    )
    from src.managers.project_manager import ProjectManager

    mgr = ProjectManager(current_user=TEST_ADMIN_USER)
    with patch.object(db, "execute_query", return_value=[]) as mock_q:
        mgr.list_projects(department_id=2, status="Active", limit=25, offset=0, search="Bio")
        sql_proj = mock_q.call_args.args[0]
        params_proj = mock_q.call_args.kwargs["params"]
        assert "p.department_id = %s" in sql_proj
        assert "p.status = %s" in sql_proj
        assert "p.project_name LIKE %s" in sql_proj
        assert params_proj == (2, "Active", "%Bio%", 25, 0)

        mgr.get_project_assignments(project_id=None, employee_id=35, limit=50)
        sql_asgn = mock_q.call_args.args[0]
        params_asgn = mock_q.call_args.kwargs["params"]
        assert "a.employee_id = %s" in sql_asgn
        assert "a.project_id = %s" not in sql_asgn
        assert params_asgn == (35, 50)


def test_project_ui_directory_create_and_update_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/2_Project_Management.py").run()

    assert not at.exception
    assert not at.error
    # Project Directory (at.dataframe[0]) starts with 3 [DEMO] projects
    assert len(at.dataframe[0].value) == 3
    assert "Project ID" in at.dataframe[0].value.columns
    assert all("_" not in column for column in at.dataframe[0].value.columns)

    # Search and filter empty state
    at.text_input(key="proj_dir_search").set_value("NoSuchProjectXYZ").run()
    assert any("No projects match" in str(i.value) for i in at.info)
    at.text_input(key="proj_dir_search").set_value("").run()

    # Invalid project creation (empty project name) -> validation error
    next(b for b in at.button if b.label == "Create Project").click().run()
    assert not at.exception
    assert any("project_name cannot be empty" in str(e.value) for e in at.error)

    # Valid project creation
    at.text_input(key="create_proj_name").set_value("[DEMO] Warehouse Upgrade")
    at.selectbox(key="create_proj_dept").set_value(2)
    at.selectbox(key="create_proj_status").set_value("Active")
    at.number_input(key="create_proj_budget").set_value(120000.0)
    at.date_input(key="create_proj_start").set_value(date(2025, 1, 10))
    next(b for b in at.button if b.label == "Create Project").click().run()

    assert not at.exception
    assert any("Project 904 created" in str(s.value) and "temporary" in str(s.value) for s in at.success)

    # Verify read-only Project ID on Update Project form and update budget/name
    assert at.text_input(key="upd_proj_ro_id_901").disabled is True
    at.number_input(key="upd_proj_budget_901").set_value(275000.0)
    next(b for b in at.button if b.label == "Save Project Updates").click().run()
    assert not at.exception
    assert any("Project 901 updated" in str(s.value) for s in at.success)
    proj_mgr = at.session_state[shell.SESSION_STATE_KEY].project_manager
    assert float(proj_mgr.get_project(901)["budget"]) == pytest.approx(275000.0)


def test_project_ui_assignment_warning_validation_and_directory_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/2_Project_Management.py").run()

    # Employee 9001 initially has 75% allocation on Project 901 (BioSensor Analytics)
    # Selecting Project 902 (Enterprise CRM Pilot, Active) + 50% shows >100% warning BEFORE submit
    at.number_input(key="assign_emp_id").set_value(9001).run()
    at.selectbox(key="assign_proj_id").set_value(902)
    at.number_input(key="assign_alloc_pct").set_value(50.0)
    at.date_input(key="assign_start_date").set_value(date(2025, 2, 1)).run()

    assert not at.exception
    assert any("125.0%" in str(w.value) and "does not block submission" in str(w.value) for w in at.warning)

    # Confirm >100% warning does NOT block valid submission on Project 902
    at.button(key="assign_submit_btn").click().run()
    assert not at.exception
    assert any(
        "Assignment created" in str(s.value)
        and "Project ID 902" in str(s.value)
        and "temporary" in str(s.value)
        for s in at.success
    )

    # Attempting to assign Employee 9001 to Completed Project 903 -> rejected by manager
    at.selectbox(key="assign_proj_id").set_value(903)
    at.date_input(key="assign_start_date").set_value(date(2023, 6, 1))
    at.button(key="assign_submit_btn").click().run()
    assert not at.exception
    assert any("Assignment rejected" in str(e.value) and "Completed" in str(e.value) for e in at.error)

    # Attempting overlapping assignment on Project 901 -> rejected by manager
    at.selectbox(key="assign_proj_id").set_value(901)
    at.date_input(key="assign_start_date").set_value(date(2024, 1, 1))
    at.button(key="assign_submit_btn").click().run()
    assert not at.exception
    assert any("Assignment rejected" in str(e.value) and "overlaps" in str(e.value) for e in at.error)

    # Assignment directory filtered by Employee ID 9001 (All Projects) shows both 901 and 902
    at.selectbox(key="assign_dir_proj").set_value(0)
    at.text_input(key="assign_dir_emp").set_value("9001").run()
    assert not at.exception
    # Last dataframe is Assignment Directory
    assign_dir_df = at.dataframe[-1].value
    assert set(assign_dir_df["Project ID"].tolist()) == {901, 902}

    # Filter Assignment directory specifically to Project 902
    at.selectbox(key="assign_dir_proj").set_value(902).run()
    assert set(at.dataframe[-1].value["Project ID"].tolist()) == {902}


def test_live_project_ui_and_isolated_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    DatabaseConnection.reset_instance()
    try:
        load_config()
    except ConfigurationError as exc:
        pytest.skip(f"Local .env MySQL config not present: {exc}")

    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    temp_emp_id: int | None = None
    temp_proj_id: int | None = None
    emp_mgr = None
    proj_mgr = None
    try:
        at.run()
        bind_test_user(at)
        at.switch_page("pages/2_Project_Management.py").run()
        assert not at.exception
        assert not at.error

        state = at.session_state[shell.SESSION_STATE_KEY]
        emp_mgr = state.employee_manager
        proj_mgr = state.project_manager

        # Isolated temporary employee (sync_dwh=False avoids touching Dim_Employee)
        temp_emp_id = emp_mgr.add_employee(
            Employee(
                first_name="TempProj",
                last_name="Assignee",
                department_id=2,
                job_role="Research Scientist",
                job_level=2,
                monthly_income=6000.0,
                hire_date=date(2024, 1, 1),
            ),
            sync_dwh=False,
        )

        # Create isolated temporary project via UI
        at.text_input(key="create_proj_name").set_value("Temp UI Verification Project")
        at.selectbox(key="create_proj_dept").set_value(2)
        at.selectbox(key="create_proj_status").set_value("Active")
        at.number_input(key="create_proj_budget").set_value(45000.0)
        at.date_input(key="create_proj_start").set_value(date(2024, 2, 1))
        next(b for b in at.button if b.label == "Create Project").click().run()
        assert not at.exception
        assert not at.error

        created_df = proj_mgr.list_projects(search="Temp UI Verification Project", limit=5)
        assert len(created_df) == 1
        temp_proj_id = int(created_df.iloc[0]["project_id"])

        # Assign isolated employee to isolated project via UI
        at.number_input(key="assign_emp_id").set_value(temp_emp_id).run()
        at.selectbox(key="assign_proj_id").set_value(temp_proj_id)
        at.number_input(key="assign_alloc_pct").set_value(60.0)
        at.date_input(key="assign_start_date").set_value(date(2025, 1, 15))
        at.button(key="assign_submit_btn").click().run()
        assert not at.exception
        assert any(f"Project ID {temp_proj_id}" in str(s.value) for s in at.success)
    finally:
        if proj_mgr is not None and temp_proj_id is not None:
            proj_mgr.execute_write("DELETE FROM Projects WHERE project_id = %s", (temp_proj_id,), schema="oltp")
        if emp_mgr is not None and temp_emp_id is not None:
            emp_mgr.delete_employee(temp_emp_id)
        DatabaseConnection.reset_instance()
