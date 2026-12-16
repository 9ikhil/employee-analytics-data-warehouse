"""Milestone 5 Step 6: End-to-end integration QA across all 5 Streamlit pages and managers."""

from __future__ import annotations

import importlib
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from app import shell
from src.config import ConfigurationError, DatabaseConfig, load_config
from src.db_manager import DatabaseConnection
from src.managers.analytics_manager import AnalyticsManager
from auth_support import TEST_ADMIN_USER, login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


@pytest.fixture(autouse=True)
def _clean_analytics_cache():
    yield
    try:
        importlib.import_module("app.pages.4_Analytics_Dashboard").clear_analytics_caches()
    except Exception:
        pass


def test_analytics_db_side_pagination_sql_and_live_reconciliation() -> None:
    """Verify DB-side LIMIT/OFFSET + summary SQL parameterization and live 97k tie reconciliation."""
    DatabaseConnection.reset_instance()
    dummy = DatabaseConnection.get_instance(
        DatabaseConfig(host="localhost", port=3306, user="u", password="p", use_mock=False)
    )
    ana = AnalyticsManager(current_user=TEST_ADMIN_USER)

    with patch.object(dummy, "execute_query", return_value=[]) as mock_q:
        ana.top_performers_by_department(top_n=3, department="Sales", limit=25, offset=50)
        sql_page = mock_q.call_args.args[0]
        params_page = mock_q.call_args.kwargs["params"]
        assert "rank_in_dept <= %s" in sql_page
        assert "department_name = %s" in sql_page
        assert "LIMIT %s OFFSET %s" in sql_page
        assert params_page == (3, "Sales", 25, 50)

        ana.top_performers_summary(top_n=3, department="Sales")
        sql_sum = mock_q.call_args.args[0]
        params_sum = mock_q.call_args.kwargs["params"]
        assert "GROUP BY rank_in_dept" in sql_sum
        assert params_sum == (3, "Sales")

    DatabaseConnection.reset_instance()
    if not Path(".env").exists():
        return

    try:
        load_config()
    except ConfigurationError:
        return

    try:
        summary = ana.top_performers_summary(top_n=3)
        assert summary["total_rows"] == 97_637
        assert summary["rank_counts"] == {1: 1618, 2: 14605, 3: 81414}

        p1 = ana.top_performers_by_department(top_n=3, limit=25, offset=0)
        p2 = ana.top_performers_by_department(top_n=3, limit=25, offset=25)
        assert len(p1) == 25 and len(p2) == 25
        assert set(p1["employee_id"]).isdisjoint(set(p2["employee_id"]))
    finally:
        DatabaseConnection.reset_instance()


def test_e2e_full_lifecycle_across_all_5_pages_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise complete E2E workflows across Home, Employees, Projects, Reviews, and Analytics in mock mode."""
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    at.run()
    login_demo(at)
    assert not at.exception
    assert at.button(key="sidebar_refresh_conn").label == "Reset Demo Session"

    # 1. Employee Onboarding & Rerun Non-Duplication & Update & Dept Transfer
    at.switch_page("pages/1_Employee_Management.py").run()
    at.text_input(key="onb_first_name").set_value("[DEMO] Elena")
    at.text_input(key="onb_last_name").set_value("Rostova")
    at.selectbox(key="onb_dept").set_value(2)
    at.number_input(key="onb_income").set_value(7000.0)
    at.date_input(key="onb_hire_date").set_value(date(2024, 1, 15))
    next(b for b in at.button if b.label == "Onboard Employee").click().run()
    assert not at.exception

    emp_mgr = at.session_state[shell.SESSION_STATE_KEY].employee_manager
    elena_df = emp_mgr.list_employees(search="Rostova")
    assert len(elena_df) == 1
    elena_id = int(elena_df.iloc[0]["employee_id"])

    # Unrelated rerun must not create duplicate employee
    at.run()
    assert len(emp_mgr.list_employees(search="Rostova")) == 1

    # Update salary & transfer dept -> SCD2 history grows to 2 versions
    at.number_input(key="upd_lookup_id").set_value(elena_id)
    at.button(key="upd_load_btn").click().run()
    at.number_input(key=f"upd_income_{elena_id}").set_value(7500.0)
    next(b for b in at.button if b.label == "Save Attribute Updates").click().run()
    assert float(emp_mgr.get_employee(elena_id)["monthly_income"]) == pytest.approx(7500.0)

    at.number_input(key="scd_lookup_id").set_value(elena_id)
    at.button(key="scd_load_btn").click().run()
    at.selectbox(key=f"scd_new_dept_{elena_id}").set_value(3)
    at.number_input(key=f"scd_new_salary_{elena_id}").set_value(8200.0)
    at.date_input(key=f"scd_eff_date_{elena_id}").set_value(date(2025, 6, 1))
    next(b for b in at.button if b.label == "Apply Department Change").click().run()
    assert len(emp_mgr.get_employee_scd_history(elena_id)) == 2

    # 2. Project Creation, Invalid Rejection & Valid Assignment
    at.switch_page("pages/2_Project_Management.py").run()
    at.text_input(key="create_proj_name").set_value("[DEMO] E2E Audit Project")
    at.selectbox(key="create_proj_dept").set_value(3)
    at.selectbox(key="create_proj_status").set_value("Active")
    at.number_input(key="create_proj_budget").set_value(95000.0)
    at.date_input(key="create_proj_start").set_value(date(2024, 2, 1))
    next(b for b in at.button if b.label == "Create Project").click().run()

    proj_mgr = at.session_state[shell.SESSION_STATE_KEY].project_manager
    proj_df = proj_mgr.list_projects(search="E2E Audit Project")
    assert len(proj_df) == 1
    audit_pid = int(proj_df.iloc[0]["project_id"])

    # Invalid assignment before hire_date rejected
    at.number_input(key="assign_emp_id").set_value(elena_id).run()
    at.selectbox(key="assign_proj_id").set_value(audit_pid)
    at.date_input(key="assign_start_date").set_value(date(2024, 1, 1))
    at.button(key="assign_submit_btn").click().run()
    assert any("hire_date" in str(e.value) for e in at.error)

    # Valid assignment succeeds
    at.date_input(key="assign_start_date").set_value(date(2025, 7, 1))
    at.number_input(key="assign_alloc_pct").set_value(40.0)
    at.button(key="assign_submit_btn").click().run()
    assert any(f"Project ID {audit_pid}" in str(s.value) for s in at.success)

    # 3. Performance Review Submit, Invalid Date Rejection & Update
    at.switch_page("pages/3_Performance_Reviews.py").run()
    at.number_input(key="sub_rev_emp_id").set_value(elena_id).run()
    at.selectbox(key="sub_rev_proj").set_value(audit_pid)
    at.date_input(key="sub_rev_date").set_value(date(2023, 12, 1))
    next(b for b in at.button if b.label == "Submit Review").click().run()
    assert any("hire_date" in str(e.value) for e in at.error)

    at.date_input(key="sub_rev_date").set_value(date(2025, 8, 1))
    at.number_input(key="sub_rev_perf").set_value(5)
    at.text_area(key="sub_rev_comments").set_value("[DEMO] Initial E2E review")
    next(b for b in at.button if b.label == "Submit Review").click().run()

    rev_mgr = at.session_state[shell.SESSION_STATE_KEY].review_manager
    elena_revs = rev_mgr.list_reviews(employee_id=elena_id)
    assert len(elena_revs) == 1
    new_rid = int(elena_revs.iloc[0]["review_id"])

    at.number_input(key="rev_detail_lookup_id").set_value(new_rid)
    at.button(key="rev_detail_load_btn").click().run()
    at.number_input(key=f"upd_rev_perf_{new_rid}").set_value(4)
    at.text_area(key=f"upd_rev_comments_{new_rid}").set_value("[DEMO] Updated QA review")
    next(b for b in at.button if b.label == "Save Review Updates").click().run()
    assert rev_mgr.get_review(new_rid)["performance_rating"] == 4

    # 4. Analytics Dashboard reflects new records after Refresh + SCD2 lookup
    at.switch_page("pages/4_Analytics_Dashboard.py").run()
    at.button(key="analytics_refresh_btn").click().run()
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Total Employees"] == "5"
    assert metrics["Total Performance Reviews"] == "5"
    assert metrics["Active Projects"] == "3"

    at.text_input(key="dash_scd_emp_id").set_value(str(elena_id)).run()
    scd_view = at.dataframe[-1].value
    assert list(scd_view["record_status"]) == ["Historical", "Current Active"]

def test_e2e_isolated_live_mysql_workflows_and_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Execute full E2E UI workflows against live local MySQL using isolated records and full cleanup."""
    DatabaseConnection.reset_instance()
    try:
        load_config()
    except ConfigurationError as exc:
        pytest.skip(f"Local .env MySQL config not present: {exc}")

    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    at = AppTest.from_file(APP_ENTRY, default_timeout=45)
    temp_emp_id: int | None = None
    temp_proj_id: int | None = None
    emp_mgr = None
    proj_mgr = None
    rev_mgr = None

    try:
        at.run()
        bind_test_user(at)
        assert not at.exception
        assert not at.error
        assert at.button(key="sidebar_refresh_conn").label == "Refresh Connection"

        # 1. Onboard isolated employee -> update attribute -> department transfer + SCD2
        at.switch_page("pages/1_Employee_Management.py").run()
        at.text_input(key="onb_first_name").set_value("QAIntegration")
        at.text_input(key="onb_last_name").set_value("TempUser")
        at.selectbox(key="onb_dept").set_value(2)
        at.number_input(key="onb_income").set_value(6400.0)
        at.date_input(key="onb_hire_date").set_value(date(2025, 1, 10))
        next(b for b in at.button if b.label == "Onboard Employee").click().run()
        assert not at.exception
        assert not at.error

        state = at.session_state[shell.SESSION_STATE_KEY]
        emp_mgr = state.employee_manager
        proj_mgr = state.project_manager
        rev_mgr = state.review_manager

        found_emp = emp_mgr.list_employees(limit=5, search="QAIntegration TempUser")
        assert len(found_emp) == 1
        temp_emp_id = int(found_emp.iloc[0]["employee_id"])
        assert temp_emp_id > 100_000

        # Update overtime
        at.number_input(key="upd_lookup_id").set_value(temp_emp_id)
        at.button(key="upd_load_btn").click().run()
        at.selectbox(key=f"upd_overtime_{temp_emp_id}").set_value("Y")
        next(b for b in at.button if b.label == "Save Attribute Updates").click().run()
        assert emp_mgr.get_employee(temp_emp_id)["overtime"] == "Y"

        # Department transfer -> OLTP History + Dim_Employee SCD2 sync
        at.number_input(key="scd_lookup_id").set_value(temp_emp_id)
        at.button(key="scd_load_btn").click().run()
        at.selectbox(key=f"scd_new_dept_{temp_emp_id}").set_value(3)
        at.number_input(key=f"scd_new_salary_{temp_emp_id}").set_value(7300.0)
        at.date_input(key=f"scd_eff_date_{temp_emp_id}").set_value(date(2026, 12, 10))
        next(b for b in at.button if b.label == "Apply Department Change").click().run()
        assert any("OLTP Update Succeeded (Committed)" in str(s.value) for s in at.success)
        assert any("DWH Synchronization Succeeded" in str(s.value) for s in at.success)

        # 2. Create isolated project & assign isolated employee
        at.switch_page("pages/2_Project_Management.py").run()
        at.text_input(key="create_proj_name").set_value("QA Isolated Integration Project")
        at.selectbox(key="create_proj_dept").set_value(3)
        at.selectbox(key="create_proj_status").set_value("Active")
        at.date_input(key="create_proj_start").set_value(date(2025, 1, 1))
        next(b for b in at.button if b.label == "Create Project").click().run()
        proj_found = proj_mgr.list_projects(search="QA Isolated Integration Project", limit=5)
        assert len(proj_found) == 1
        temp_proj_id = int(proj_found.iloc[0]["project_id"])

        at.number_input(key="assign_emp_id").set_value(temp_emp_id).run()
        at.selectbox(key="assign_proj_id").set_value(temp_proj_id)
        at.number_input(key="assign_alloc_pct").set_value(50.0)
        at.date_input(key="assign_start_date").set_value(date(2025, 3, 1))
        at.button(key="assign_submit_btn").click().run()
        assert any(f"Project ID {temp_proj_id}" in str(s.value) for s in at.success)

        # 3. Submit review, inspect, and update review
        at.switch_page("pages/3_Performance_Reviews.py").run()
        at.number_input(key="sub_rev_emp_id").set_value(temp_emp_id).run()
        at.selectbox(key="sub_rev_proj").set_value(temp_proj_id)
        at.date_input(key="sub_rev_date").set_value(date(2025, 9, 1))
        at.number_input(key="sub_rev_perf").set_value(4)
        next(b for b in at.button if b.label == "Submit Review").click().run()
        assert not at.error

        revs = rev_mgr.list_reviews(employee_id=temp_emp_id, limit=5)
        assert len(revs) == 1
        temp_rid = int(revs.iloc[0]["review_id"])

        at.number_input(key="rev_detail_lookup_id").set_value(temp_rid)
        at.button(key="rev_detail_load_btn").click().run()
        at.number_input(key=f"upd_rev_perf_{temp_rid}").set_value(5)
        next(b for b in at.button if b.label == "Save Review Updates").click().run()
        assert rev_mgr.get_review(temp_rid)["performance_rating"] == 5

        # 4. Analytics Dashboard reflects employee headcount + SCD2 history immediately after refresh
        at.switch_page("pages/4_Analytics_Dashboard.py").run()
        at.button(key="analytics_refresh_btn").click().run()
        assert {m.label: m.value for m in at.metric}["Total Employees"] == "100,001"
        at.text_input(key="dash_scd_emp_id").set_value(str(temp_emp_id)).run()
        assert list(at.dataframe[-1].value["record_status"]) == ["Historical", "Current Active"]
    finally:
        if emp_mgr is not None and temp_emp_id is not None:
            emp_mgr.execute_write("DELETE FROM Dim_Employee WHERE employee_id = %s", (temp_emp_id,), schema="dwh")
        if rev_mgr is not None and temp_emp_id is not None:
            rev_mgr.execute_write("DELETE FROM Reviews WHERE employee_id = %s", (temp_emp_id,), schema="oltp")
        if proj_mgr is not None and temp_proj_id is not None:
            proj_mgr.execute_write("DELETE FROM Projects WHERE project_id = %s", (temp_proj_id,), schema="oltp")
        if emp_mgr is not None and temp_emp_id is not None:
            emp_mgr.delete_employee(temp_emp_id)
        DatabaseConnection.reset_instance()

    # Confirm baseline 100,000 employees & 100,000 reviews remain intact after cleanup
    _, _, _, ana, _ = shell.get_managers(use_mock=False, current_user=TEST_ADMIN_USER)
    kpi_after = ana.kpi_summary()
    DatabaseConnection.reset_instance()
    assert kpi_after["total_employees"] == 100_000
    assert kpi_after["total_reviews"] == 100_000
