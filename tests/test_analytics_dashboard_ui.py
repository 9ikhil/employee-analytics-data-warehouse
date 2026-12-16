"""Tests for Milestone 5 Step 5: Analytics Dashboard UI, Plotly charts, caching, ties, and mock mode."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from app import shell
from src.config import ConfigurationError, load_config
from src.db_manager import DatabaseConnection
from src.mocks.mock_managers import MockAnalyticsManager, MockEmployeeManager
from auth_support import TEST_ADMIN_USER, bind_test_user, login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


def _clear_dashboard_cache() -> None:
    import importlib

    mod = importlib.import_module("app.pages.4_Analytics_Dashboard")
    mod.clear_analytics_caches()


@pytest.fixture(autouse=True)
def _reset_caches():
    yield
    try:
        _clear_dashboard_cache()
    except Exception:
        pass


def test_analytics_dashboard_mock_mode_sections_and_scd2_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock mode renders all 6 analytics sections without MySQL and handles SCD2 edge cases."""
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    monkeypatch.setattr(
        shell,
        "load_config",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("load_config must not run in mock mode")),
    )

    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    at.run()
    login_demo(at)
    at.switch_page("pages/4_Analytics_Dashboard.py").run()

    assert not at.exception
    assert not at.error
    assert any("[DEMO] Mock Mode" in str(w.value) for w in at.warning)

    # KPI cards rendered
    metric_labels = {m.label: m.value for m in at.metric}
    assert metric_labels["Total Employees"] == "4"
    assert metric_labels["Total Performance Reviews"] == "4"
    assert metric_labels["Active Projects"] == "2"

    # Plotly charts rendered for YoY, Attrition, and Project Bottlenecks (3 charts)
    assert len(at.get("plotly_chart")) == 3

    # Descriptive attrition disclaimer present
    assert any("not a predictive model" in str(i.value).lower() for i in at.info)

    # YoY department filter works
    at.selectbox(key="dash_yoy_dept").set_value("Sales").run()
    assert not at.exception
    assert len(at.get("plotly_chart")) == 3

    # SCD2 lookup for 9001 distinguishes Historical vs Current Active
    scd_df = at.dataframe[-1].value
    assert list(scd_df["record_status"]) == ["Historical", "Current Active"]

    # No-history employee shows info state cleanly
    at.text_input(key="dash_scd_emp_id").set_value("999999").run()
    assert not at.exception
    assert any("No SCD Type 2 history found" in str(i.value) for i in at.info)

    # Invalid employee ID shows validation error cleanly
    at.text_input(key="dash_scd_emp_id").set_value("invalid_id").run()
    assert not at.exception
    assert any("positive whole number" in str(e.value) for e in at.error)


def test_analytics_dashboard_large_tied_rank_pagination_and_cache_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Large DENSE_RANK tie result is bounded/paginated, and Refresh Analytics clears st.cache_data."""
    tied_rows = pd.DataFrame(
        [
            {
                "department_name": "Research & Development",
                "employee_id": 1000 + i,
                "full_name": f"Tied Performer {i:03d}",
                "review_count": 2,
                "avg_rating": 5.0,
                "rank_in_dept": 1,
            }
            for i in range(120)
        ]
    )

    mock_ana = MagicMock(wraps=MockAnalyticsManager(current_user=TEST_ADMIN_USER))
    mock_ana.top_performers_summary.return_value = {"total_rows": 120, "rank_counts": {1: 120}}
    mock_ana.top_performers_by_department.side_effect = (
        lambda top_n=3, department=None, limit=None, offset=0: (
            tied_rows.iloc[offset : offset + limit].reset_index(drop=True)
            if limit is not None
            else tied_rows
        )
    )

    mock_emp = MockEmployeeManager(current_user=TEST_ADMIN_USER)
    auth_mgr = MagicMock()
    auth_mgr.get_authenticated_user.return_value = TEST_ADMIN_USER
    cached_state = shell.AppShellState(
        use_mock=False,
        mode_label="Real MySQL Database Mode",
        initialized=True,
        connection_ok=True,
        employee_manager=mock_emp,
        project_manager=MagicMock(),
        review_manager=MagicMock(),
        analytics_manager=mock_ana,
        auth_manager=auth_mgr,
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
    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    at.session_state[shell.SESSION_STATE_KEY] = cached_state
    at.run()
    at.switch_page("pages/4_Analytics_Dashboard.py").run()

    assert not at.exception
    assert not at.error
    assert mock_ana.kpi_summary.call_count == 1
    assert mock_ana.top_performers_by_department.call_count == 1

    # Bounded page rendering: 25 of 120 tied rows shown with explicit tie/pagination notice
    assert any(
        "120" in str(i.value) and "95" in str(i.value) and "additional tied/ranked employees" in str(i.value)
        for i in at.info
    )
    top_perf_page1 = at.dataframe[1].value
    assert "rank_in_dept" in top_perf_page1.columns
    assert len(top_perf_page1) == 25
    assert int(top_perf_page1.iloc[0]["employee_id"]) == 1000

    # Advancing page fetches ONLY offset=25 via DB-side pagination (page 1 stays cached!)
    at.button(key="dash_top_next").click().run()
    assert not at.exception
    assert mock_ana.top_performers_summary.call_count == 1
    assert mock_ana.top_performers_by_department.call_count == 2
    assert mock_ana.top_performers_by_department.call_args.kwargs == {
        "top_n": 3,
        "department": None,
        "limit": 25,
        "offset": 25,
    }
    assert int(at.dataframe[1].value.iloc[0]["employee_id"]) == 1025

    # Returning to page 1 hits the cached page (no extra query!)
    at.button(key="dash_top_prev").click().run()
    assert not at.exception
    assert mock_ana.top_performers_by_department.call_count == 2

    # Clicking Refresh Analytics Data clears @st.cache_data and re-queries managers
    at.button(key="analytics_refresh_btn").click().run()
    assert not at.exception
    assert mock_ana.kpi_summary.call_count == 2
    assert mock_ana.top_performers_by_department.call_count == 3


def test_analytics_dashboard_handles_empty_and_null_results_gracefully(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty DataFrames and NULL/None KPI values render clean fallbacks without crashes."""
    empty_ana = MagicMock()
    empty_ana.kpi_summary.return_value = {
        "total_employees": None,
        "total_reviews": 0,
        "avg_rating": None,
        "attrition_count": None,
        "attrition_rate": None,
        "active_projects": 0,
    }
    empty_ana.yoy_performance_trend.return_value = pd.DataFrame(
        columns=["year", "department_name", "review_count", "avg_rating", "prev_year_avg_rating", "yoy_rating_delta"]
    )
    empty_ana.top_performers_summary.return_value = {"total_rows": 0, "rank_counts": {}}
    empty_ana.top_performers_by_department.return_value = pd.DataFrame(
        columns=["department_name", "employee_id", "full_name", "review_count", "avg_rating", "rank_in_dept"]
    )
    empty_ana.attrition_risk_by_department.return_value = pd.DataFrame(
        columns=["department_name", "headcount", "attrition_count", "attrition_rate"]
    )
    empty_ana.project_bottlenecks.return_value = pd.DataFrame(
        columns=["project_id", "project_name", "status", "assigned_count", "avg_allocation_pct", "review_count"]
    )
    empty_ana.employee_scd_history.return_value = pd.DataFrame(
        columns=["employee_key", "employee_id", "full_name", "version_number"]
    )

    empty_emp = MagicMock()
    empty_emp.list_departments.return_value = []

    empty_state = shell.AppShellState(
        use_mock=True,
        mode_label="[DEMO] Mock Mode",
        initialized=True,
        connection_ok=False,
        employee_manager=empty_emp,
        project_manager=MagicMock(),
        review_manager=MagicMock(),
        analytics_manager=empty_ana,
        authenticated_user=TEST_ADMIN_USER,
    )

    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.session_state[shell.SESSION_STATE_KEY] = empty_state
    at.run()
    at.switch_page("pages/4_Analytics_Dashboard.py").run()

    assert not at.exception
    assert not at.error
    metric_labels = {m.label: m.value for m in at.metric}
    assert metric_labels["Total Employees"] == "0"
    assert metric_labels["Overall Avg Rating"] == "0.00 / 5.00"
    assert len(at.info) >= 5  # empty state info boxes rendered safely


def test_live_analytics_dashboard_renders_100k_dwh_with_bounded_pagination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify real-mode Analytics Dashboard against live MySQL Star Schema views without mutations."""
    DatabaseConnection.reset_instance()
    try:
        load_config()
    except ConfigurationError as exc:
        pytest.skip(f"Local .env MySQL config not present: {exc}")

    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    at = AppTest.from_file(APP_ENTRY, default_timeout=45)
    try:
        at.run()
        bind_test_user(at)
        at.switch_page("pages/4_Analytics_Dashboard.py").run()
        assert not at.exception
        assert not at.error

        metric_labels = {m.label: m.value for m in at.metric}
        assert metric_labels["Total Employees"] == "100,000"
        assert metric_labels["Total Performance Reviews"] == "100,000"

        # Bounded top performers table (25 rows shown even though 97k+ tied rows returned)
        top_df = at.dataframe[1].value
        assert "rank_in_dept" in top_df.columns
        assert len(top_df) == 25
        # All 3 Plotly charts rendered
        assert len(at.get("plotly_chart")) == 3
        # Employee 35 SCD2 timeline shows 4 versions
        assert len(at.dataframe[-1].value) == 4
    finally:
        DatabaseConnection.reset_instance()
