"""Tests for Milestone 5 Step 2: Employee Management UI, search, and SCD2 status handling."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from app import shell
from src.config import ConfigurationError, DatabaseConfig, load_config
from src.db_manager import DatabaseConnection, DatabaseError
from src.entities.employee import Employee
from src.factory import get_managers
from src.managers.employee_manager import (
    DepartmentChangeResult,
    EmployeeManager,
    SCD2SyncError,
)
from src.mocks.mock_managers import MockEmployeeManager
from auth_support import TEST_ADMIN_USER, bind_test_user, login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


def _all_rendered_text(at: AppTest) -> str:
    parts: list[str] = []
    for attr in ("title", "header", "subheader", "markdown", "caption", "info", "success", "warning", "error", "text"):
        for elem in getattr(at, attr, []):
            parts.append(str(getattr(elem, "value", "")))
        for elem in getattr(at.sidebar, attr, []):
            parts.append(str(getattr(elem, "value", "")))
    return "\n".join(parts)


# -----------------------------------------------------------------------------
# Backend search & OLTP/DWH partial-sync unit tests
# -----------------------------------------------------------------------------
def test_employee_manager_search_sql_and_partial_sync_error() -> None:
    DatabaseConnection.reset_instance()
    db = DatabaseConnection.get_instance(
        DatabaseConfig(host="localhost", port=3306, user="u", password="p", use_mock=False)
    )
    mgr = EmployeeManager(current_user=TEST_ADMIN_USER)

    with patch.object(db, "execute_query", return_value=[]) as mock_q:
        mgr.list_employees(department_id=2, limit=25, offset=0, search="35")
        sql_id = mock_q.call_args.args[0]
        params_id = mock_q.call_args.kwargs["params"]
        assert "e.employee_id = %s" in sql_id
        assert params_id == (2, 35, 25, 0)

        mgr.list_employees(limit=25, offset=0, search="Carter")
        sql_name = mock_q.call_args.args[0]
        params_name = mock_q.call_args.kwargs["params"]
        assert "LIKE %s" in sql_name
        assert params_name == ("%Carter%", "%Carter%", "%Carter%", 25, 0)

    # Simulate OLTP commit succeeding, then DWH sp_scd2_dim_employee_single failing
    mock_conn = MagicMock()
    mock_conn.is_connected.return_value = True
    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = {
        "employee_id": 50,
        "department_id": 2,
        "job_role": "Research Scientist",
        "job_level": 2,
        "monthly_income": Decimal("5000.00"),
    }
    mock_conn.cursor.return_value = mock_cursor

    with patch.object(db, "get_connection", return_value=mock_conn), patch.object(
        db, "call_procedure", side_effect=DatabaseError("DWH procedure failed")
    ):
        res = mgr.update_employee_department(
            50, new_department_id=3, effective_date="2026-12-10", return_details=True
        )
        assert res.updated is True
        assert res.oltp_committed is True
        assert res.dwh_synced is False
        assert "DWH procedure failed" in (res.error_message or "")
        mock_conn.commit.assert_called_once()

        with pytest.raises(SCD2SyncError) as exc_info:
            mgr.update_employee_department(50, new_department_id=3, effective_date="2026-12-10")
        assert exc_info.value.oltp_committed is True
        assert exc_info.value.dwh_synced is False


# -----------------------------------------------------------------------------
# Streamlit AppTest workflows in [DEMO] Mock Mode
# -----------------------------------------------------------------------------
def test_employee_ui_directory_search_and_empty_state_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/1_Employee_Management.py").run()

    assert not at.exception
    assert len(at.dataframe) >= 1
    assert len(at.dataframe[0].value) == 4  # 4 initial [DEMO] employees

    # Search by name
    at.text_input(key="emp_dir_search").set_value("Carter").run()
    assert len(at.dataframe[0].value) == 1
    assert int(at.dataframe[0].value.iloc[0]["employee_id"]) == 9001

    # Search by non-existent term -> clear empty state
    at.text_input(key="emp_dir_search").set_value("NoSuchEmployee999").run()
    assert any("No employees match" in str(i.value) for i in at.info)


def test_employee_ui_onboarding_and_validation_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/1_Employee_Management.py").run()

    # Invalid empty first_name -> validation error
    at.button[0]  # ensure widgets exist
    submit_onb = next(b for b in at.button if b.label == "Onboard Employee")
    submit_onb.click().run()
    assert not at.exception
    assert any("first_name cannot be empty" in str(e.value) for e in at.error)

    # Duplicate explicit employee_id (9001) -> rejected
    at.text_input(key="onb_first_name").set_value("[DEMO] Maya")
    at.text_input(key="onb_last_name").set_value("Lin")
    at.text_input(key="onb_custom_id").set_value("9001")
    next(b for b in at.button if b.label == "Onboard Employee").click().run()
    assert not at.exception
    assert any("already exists" in str(e.value) for e in at.error)

    # Valid auto-ID onboarding
    at.text_input(key="onb_first_name").set_value("[DEMO] Maya")
    at.text_input(key="onb_last_name").set_value("Lin")
    at.text_input(key="onb_custom_id").set_value("")
    next(b for b in at.button if b.label == "Onboard Employee").click().run()
    assert not at.exception
    assert any("Employee ID 9005" in str(s.value) and "not persisted to MySQL" in str(s.value) for s in at.success)

    emp_mgr = at.session_state[shell.SESSION_STATE_KEY].employee_manager
    assert emp_mgr.get_employee(9005)["first_name"] == "[DEMO] Maya"


def test_employee_ui_update_and_department_scd2_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/1_Employee_Management.py").run()

    # Employee ID and Department must be read-only on the attribute update form
    assert at.text_input(key="upd_ro_id_9001").disabled is True
    assert at.text_input(key="upd_ro_dept_9001").disabled is True

    # Update monthly_income on Employee 9001
    at.number_input(key="upd_income_9001").set_value(9900.0)
    next(b for b in at.button if b.label == "Save Attribute Updates").click().run()
    assert not at.exception
    assert any("Updated Employee ID 9001" in str(s.value) for s in at.success)

    # Department transfer for Employee 9001 (dept 2 -> 3) and SCD2 timeline verification
    at.selectbox(key="scd_new_dept_9001").set_value(3)
    at.number_input(key="scd_new_salary_9001").set_value(10800.0)
    at.date_input(key="scd_eff_date_9001").set_value(date(2026, 12, 10))
    next(b for b in at.button if b.label == "Apply Department Change").click().run()

    assert not at.exception
    assert any("In-memory SCD Type 2 timeline updated" in str(s.value) for s in at.success)

    emp_mgr = at.session_state[shell.SESSION_STATE_KEY].employee_manager
    hist = emp_mgr.get_employee_scd_history(9001)
    assert len(hist) == 3
    assert int(hist.iloc[-1]["department_id"]) == 3
    assert list(hist["is_current"]) == [0, 0, 1]


def test_employee_ui_reports_oltp_success_and_dwh_failure_separately(monkeypatch: pytest.MonkeyPatch) -> None:
    """When OLTP commits and DWH SCD2 proc fails, the UI must show OLTP success and DWH failure separately."""
    mock_emp_mgr = MockEmployeeManager(current_user=TEST_ADMIN_USER)
    partial_mgr = MagicMock(wraps=mock_emp_mgr)
    partial_mgr.update_employee_department.return_value = DepartmentChangeResult(
        updated=True,
        oltp_committed=True,
        dwh_synced=False,
        error_message="Simulated DWH procedure lock timeout",
    )

    real_style_state = shell.AppShellState(
        use_mock=False,
        mode_label="Real MySQL Database Mode",
        initialized=True,
        connection_ok=True,
        employee_manager=partial_mgr,
        project_manager=MagicMock(),
        review_manager=MagicMock(),
        analytics_manager=MagicMock(),
        authenticated_user=TEST_ADMIN_USER,
        config_summary={
            "host": "localhost",
            "port": 3306,
            "staging_schema": "employee_staging",
            "oltp_schema": "employee_oltp",
            "dwh_schema": "employee_dwh",
        },
    )

    monkeypatch.setattr(shell, "should_use_mock", lambda: False)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.session_state[shell.SESSION_STATE_KEY] = real_style_state
    at.run()
    at.switch_page("pages/1_Employee_Management.py").run()

    # Default loaded SCD2 lookup in real mode is 35; load existing mock-backed emp 9001 cleanly
    at.number_input(key="scd_lookup_id").set_value(9001)
    at.button(key="scd_load_btn").click().run()

    at.selectbox(key="scd_new_dept_9001").set_value(3)
    next(b for b in at.button if b.label == "Apply Department Change").click().run()

    assert not at.exception
    success_msgs = [str(s.value) for s in at.success]
    error_msgs = [str(e.value) for e in at.error]
    assert any("OLTP Update Succeeded (Committed)" in msg for msg in success_msgs)
    assert any(
        "DWH Synchronization Failed" in msg
        and "remains committed" in msg
        and "Simulated DWH procedure lock timeout" in msg
        for msg in error_msgs
    )


# -----------------------------------------------------------------------------
# Live MySQL integration check (read-only UI + isolated temporary cleanup)
# -----------------------------------------------------------------------------
def test_live_employee_ui_and_isolated_crud_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    DatabaseConnection.reset_instance()
    try:
        load_config()
    except ConfigurationError as exc:
        pytest.skip(f"Local .env MySQL config not present: {exc}")

    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    temp_id: int | None = None
    emp_mgr = None
    try:
        at.run()
        bind_test_user(at)
        at.switch_page("pages/1_Employee_Management.py").run()
        assert not at.exception
        assert not at.error

        # Directory renders paginated subset (<= 25 rows, never 100k) and SCD2 history for ID 35
        assert len(at.dataframe) >= 2
        assert len(at.dataframe[0].value) == 25
        assert len(at.dataframe[1].value) == 4  # Employee 35 has 4 SCD2 versions

        emp_mgr = at.session_state[shell.SESSION_STATE_KEY].employee_manager

        # Isolated onboard + department change + cleanup (never modifies seeded 1..100000)
        at.text_input(key="onb_first_name").set_value("StreamlitTemp")
        at.text_input(key="onb_last_name").set_value("Verifier")
        at.date_input(key="onb_hire_date").set_value(date(2025, 2, 1))
        next(b for b in at.button if b.label == "Onboard Employee").click().run()
        assert not at.exception
        assert not at.error

        # Locate the newly inserted temporary employee via search
        found = emp_mgr.list_employees(limit=10, search="StreamlitTemp Verifier")
        assert len(found) == 1
        temp_id = int(found.iloc[0]["employee_id"])
        assert temp_id > 100_000

        # Perform department change via the SCD2 tab on the isolated temp employee
        at.number_input(key="scd_lookup_id").set_value(temp_id)
        at.button(key="scd_load_btn").click().run()
        assert not at.exception

        at.selectbox(key=f"scd_new_dept_{temp_id}").set_value(3)
        at.number_input(key=f"scd_new_salary_{temp_id}").set_value(7200.0)
        at.date_input(key=f"scd_eff_date_{temp_id}").set_value(date(2026, 12, 10))
        next(b for b in at.button if b.label == "Apply Department Change").click().run()

        assert not at.exception
        assert any("OLTP Update Succeeded (Committed)" in str(s.value) for s in at.success)
        assert any("DWH Synchronization Succeeded" in str(s.value) for s in at.success)
        assert len(emp_mgr.get_employee_scd_history(temp_id)) == 2
    finally:
        if emp_mgr is not None and temp_id is not None:
            emp_mgr.execute_write("DELETE FROM Dim_Employee WHERE employee_id = %s", (temp_id,), schema="dwh")
            emp_mgr.delete_employee(temp_id)
        DatabaseConnection.reset_instance()
