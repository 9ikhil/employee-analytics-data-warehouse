"""Unit and live MySQL integration tests for OOP managers, mocks, and factory."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from mysql.connector import Error as MySQLError

from src.config import DatabaseConfig
from src.db_manager import DatabaseConnection, DatabaseError
from src.entities import Employee, Project, Review
from src.factory import get_managers
from src.managers import (
    AnalyticsManager,
    BaseManager,
    EmployeeManager,
    ProjectManager,
    ReviewManager,
)
from src.mocks import (
    MockAnalyticsManager,
    MockEmployeeManager,
    MockProjectManager,
    MockReviewManager,
)
from auth_support import TEST_ADMIN_USER


@pytest.fixture(autouse=True)
def _reset_singleton():
    DatabaseConnection.reset_instance()
    yield
    DatabaseConnection.reset_instance()


def _init_dummy_singleton() -> DatabaseConnection:
    cfg = DatabaseConfig(host="localhost", port=3306, user="u", password="p")
    return DatabaseConnection.get_instance(config=cfg)


# -----------------------------------------------------------------------------
# BaseManager & Factory tests
# -----------------------------------------------------------------------------
def test_factory_mock_mode_does_not_touch_mysql(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_MOCK", "1")
    monkeypatch.delenv("DB_USER", raising=False)
    monkeypatch.delenv("DB_PASSWORD", raising=False)

    with patch("src.db_manager.mysql.connector.connect") as mock_connect:
        emp_m, proj_m, rev_m, ana_m, auth_m = get_managers()
        mock_connect.assert_not_called()

    assert isinstance(emp_m, MockEmployeeManager)
    assert isinstance(proj_m, MockProjectManager)
    assert isinstance(rev_m, MockReviewManager)
    assert isinstance(ana_m, MockAnalyticsManager)
    assert DatabaseConnection._instance is None


def test_factory_real_mode_shares_singleton_without_class_collision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setenv("DB_HOST", "localhost")
    monkeypatch.setenv("DB_USER", "u")
    monkeypatch.setenv("DB_PASSWORD", "p")

    emp_m, proj_m, rev_m, ana_m, auth_m = get_managers()
    assert isinstance(emp_m, EmployeeManager)
    assert isinstance(proj_m, ProjectManager)
    assert isinstance(rev_m, ReviewManager)
    assert isinstance(ana_m, AnalyticsManager)
    assert isinstance(emp_m, BaseManager)
    assert emp_m.db is proj_m.db is rev_m.db is ana_m.db is DatabaseConnection.get_instance()


def test_base_manager_decimal_normalization_and_empty_df() -> None:
    db = _init_dummy_singleton()
    mgr = BaseManager()

    with patch.object(
        db,
        "execute_query",
        side_effect=[
            [{"id": 1, "avg_rating": Decimal("4.2500")}],
            [],
        ],
    ):
        df = mgr.fetch_df("SELECT 1")
        assert isinstance(df.loc[0, "avg_rating"], float)
        assert df.loc[0, "avg_rating"] == pytest.approx(4.25)

        empty_df = mgr.fetch_df("SELECT 1 WHERE 1=0", columns=("a", "b"))
        assert list(empty_df.columns) == ["a", "b"]
        assert empty_df.empty


# -----------------------------------------------------------------------------
# EmployeeManager unit & rollback tests
# -----------------------------------------------------------------------------
def test_employee_manager_dept_change_rollback_on_sql_error() -> None:
    db = _init_dummy_singleton()
    mgr = EmployeeManager(current_user=TEST_ADMIN_USER)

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
    # Succeed SELECT & INSERT Employee_History, fail on UPDATE Employees
    mock_cursor.execute.side_effect = [None, None, MySQLError("Simulated failure")]
    mock_conn.cursor.return_value = mock_cursor

    with patch.object(db, "get_connection", return_value=mock_conn), patch.object(
        db, "call_procedure"
    ) as mock_proc:
        with pytest.raises(DatabaseError, match="Transaction failed"):
            mgr.update_employee_department(50, new_department_id=3, new_salary=6000.0)

        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()
        mock_proc.assert_not_called()
        mock_cursor.close.assert_called_once()


def test_employee_manager_crud_mocked() -> None:
    db = _init_dummy_singleton()
    mgr = EmployeeManager(current_user=TEST_ADMIN_USER)

    emp = Employee(
        first_name="Test",
        last_name="User",
        department_id=2,
        job_role="Research Scientist",
        job_level=2,
        monthly_income=5500.0,
        hire_date="2024-05-01",
    )
    with patch.object(db, "execute_write", return_value=100600) as mock_write, patch.object(
        db, "call_procedure"
    ) as mock_proc:
        new_id = mgr.add_employee(emp)
        assert new_id == 100600
        mock_write.assert_called_once()
        mock_proc.assert_called_once_with(
            "sp_scd2_dim_employee_single", args=(100600,), schema="dwh"
        )


# -----------------------------------------------------------------------------
# ProjectManager, ReviewManager & AnalyticsManager unit tests
# -----------------------------------------------------------------------------
def test_project_and_review_manager_validation_and_queries() -> None:
    db = _init_dummy_singleton()
    proj_mgr = ProjectManager(current_user=TEST_ADMIN_USER)
    rev_mgr = ReviewManager(current_user=TEST_ADMIN_USER)

    with pytest.raises(ValueError, match="allocation_pct"):
        proj_mgr.assign_employee(1, 2, "Lead", 120.0)
    with pytest.raises(ValueError, match="end_date"):
        proj_mgr.assign_employee(1, 2, "Lead", 50.0, assigned_date="2025-05-01", end_date="2025-01-01")

    with patch.object(db, "execute_write", return_value=19):
        pid = proj_mgr.create_project(Project("New Project", 2, "2025-01-01", budget=50000.0))
        assert pid == 19

    with patch.object(
        db, "execute_query", return_value=[{"employee_id": 1, "hire_date": date(2020, 1, 1)}]
    ), patch.object(db, "execute_write", return_value=100001):
        rid = rev_mgr.submit_review(Review(1, "2025-10-01", 4, 3, 3, 4))
        assert rid == 100001


def test_analytics_manager_empty_results_and_top_n_validation() -> None:
    db = _init_dummy_singleton()
    ana_mgr = AnalyticsManager(current_user=TEST_ADMIN_USER)

    with patch.object(db, "execute_query", return_value=[]):
        kpi = ana_mgr.kpi_summary()
        assert kpi == {
            "total_employees": 0,
            "total_reviews": 0,
            "avg_rating": 0.0,
            "attrition_count": 0,
            "attrition_rate": 0.0,
            "active_projects": 0,
        }
        assert ana_mgr.yoy_performance_trend().empty
        assert ana_mgr.attrition_risk_by_department().empty
        assert ana_mgr.project_bottlenecks().empty
        assert ana_mgr.employee_scd_history(1).empty

    with pytest.raises(ValueError, match="top_n"):
        ana_mgr.top_performers_by_department(0)


# -----------------------------------------------------------------------------
# Mock Managers interface compatibility & demo isolation
# -----------------------------------------------------------------------------
def test_mock_managers_interface_parity_and_demo_labeling() -> None:
    real_classes = (EmployeeManager, ProjectManager, ReviewManager, AnalyticsManager)
    mock_classes = (MockEmployeeManager, MockProjectManager, MockReviewManager, MockAnalyticsManager)

    for real_cls, mock_cls in zip(real_classes, mock_classes):
        real_methods = {
            m for m in dir(real_cls) if not m.startswith("_") and m not in dir(BaseManager)
        }
        mock_methods = {m for m in dir(mock_cls) if not m.startswith("_")}
        assert real_methods.issubset(mock_methods)

    emp_m, proj_m, rev_m, ana_m, _ = get_managers(use_mock=True, current_user=TEST_ADMIN_USER)
    emps = emp_m.list_employees()
    assert not emps.empty
    assert emps["first_name"].iloc[0].startswith("[DEMO]")

    new_emp_id = emp_m.add_employee(
        Employee("[DEMO] Eva", "Lopez", 1, "Human Resources", 2, 5000.0, "2024-01-01")
    )
    assert emp_m.update_employee_department(new_emp_id, 3, "Sales Executive", 6200.0)
    hist = ana_m.employee_scd_history(new_emp_id)
    assert len(hist) == 2
    assert list(hist["is_current"]) == [0, 1]
    assert hist.iloc[0]["attrition"] is None

    assert ana_m.kpi_summary()["total_employees"] == 5
    assert not ana_m.yoy_performance_trend(department="Sales").empty
    assert not ana_m.top_performers_by_department(top_n=3).empty
    assert not ana_m.attrition_risk_by_department().empty
    assert not ana_m.project_bottlenecks().empty

    pid = proj_m.create_project(Project("[DEMO] New Initiative", 2, "2025-01-01"))
    assert proj_m.get_project(pid) is not None
    rid = rev_m.submit_review(Review(new_emp_id, "2025-06-01", 5, 4, 4, 4, project_id=pid))
    assert rev_m.get_review(rid) is not None


# -----------------------------------------------------------------------------
# Live MySQL integration tests
# -----------------------------------------------------------------------------
@pytest.mark.skipif(not Path(".env").exists(), reason="Local .env required for live MySQL integration tests")
def test_live_managers_analytics_and_scd2_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_MOCK", "0")
    emp_m, proj_m, rev_m, ana_m, _ = get_managers(current_user=TEST_ADMIN_USER)

    # 1. Live AnalyticsManager checks against 100k DWH views
    kpi = ana_m.kpi_summary()
    assert kpi["total_employees"] == 100_000
    assert kpi["total_reviews"] == 100_000
    assert kpi["active_projects"] == 10

    yoy_sales = ana_m.yoy_performance_trend(department="Sales")
    assert len(yoy_sales) == 7
    assert set(yoy_sales["department_name"]) == {"Sales"}

    top_perf = ana_m.top_performers_by_department(top_n=3)
    assert set(top_perf["rank_in_dept"].unique()) == {1, 2, 3}

    assert len(ana_m.attrition_risk_by_department()) == 3
    assert len(ana_m.project_bottlenecks()) == 18
    hist_35 = ana_m.employee_scd_history(35)
    assert len(hist_35) == 4
    assert pd.isna(hist_35.iloc[0]["attrition"])
    assert pd.isna(hist_35.iloc[0]["overtime"])

    # 2. Live Project & Review read checks
    assert len(emp_m.list_departments()) == 3
    assert len(emp_m.list_employees(department_id=1, limit=10)) == 10
    assert len(proj_m.list_projects(status="Active")) == 10
    assert not proj_m.get_project_assignments(1, limit=5).empty
    assert len(rev_m.list_reviews(employee_id=35, limit=5)) == 1

    # 3. Live Employee onboarding + SCD2 department change + full cleanup
    temp_emp_id: int | None = None
    try:
        temp_emp_id = emp_m.add_employee(
            Employee(
                first_name="Temp",
                last_name="SCDTest",
                department_id=2,
                job_role="Research Scientist",
                job_level=2,
                monthly_income=6000.0,
                hire_date=date(2025, 1, 15),
                age=32,
                gender="Female",
                marital_status="Single",
                education=3,
                overtime="N",
            ),
            sync_dwh=True,
        )
        scd_before = emp_m.get_employee_scd_history(temp_emp_id)
        assert len(scd_before) == 1
        assert scd_before.iloc[0]["department_id"] == 2
        assert scd_before.iloc[0]["is_current"] == 1

        changed = emp_m.update_employee_department(
            temp_emp_id,
            new_department_id=3,
            new_job_role="Sales Executive",
            new_salary=7400.0,
            new_job_level=3,
            effective_date=date(2026, 12, 10),
        )
        assert changed is True

        scd_after = emp_m.get_employee_scd_history(temp_emp_id)
        assert len(scd_after) == 2
        assert list(scd_after["is_current"]) == [0, 1]
        assert scd_after.iloc[0]["department_id"] == 2
        assert scd_after.iloc[0]["end_date"] == date(2026, 12, 9)
        assert scd_after.iloc[0]["attrition"] == "N"
        assert scd_after.iloc[0]["overtime"] == "N"
        assert scd_after.iloc[1]["department_id"] == 3
        assert scd_after.iloc[1]["job_role"] == "Sales Executive"
        assert float(scd_after.iloc[1]["monthly_income"]) == pytest.approx(7400.0)
        assert scd_after.iloc[1]["start_date"] == date(2026, 12, 10)
        assert scd_after.iloc[1]["end_date"] == date(9999, 12, 31)
    finally:
        if temp_emp_id is not None:
            emp_m.execute_write(
                "DELETE FROM Dim_Employee WHERE employee_id = %s",
                (temp_emp_id,),
                schema="dwh",
            )
            emp_m.delete_employee(temp_emp_id)
