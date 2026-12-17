"""Unit and Streamlit UI integration tests for zero-DB-cost CSV & Executive Summary exports."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd
import pytest
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from app import shell
from src.export_utils import (
    build_executive_summary_markdown,
    build_export_filename,
    dataframe_to_csv_bytes,
    executive_summary_to_bytes,
    sanitize_csv_cell,
)
from src.mocks.mock_managers import MockAnalyticsManager, MockEmployeeManager
from auth_support import TEST_ADMIN_USER

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


@pytest.fixture(autouse=True)
def _reset_dashboard_caches():
    yield
    try:
        import importlib

        mod = importlib.import_module("app.pages.4_Analytics_Dashboard")
        mod.clear_analytics_caches()
    except Exception:
        pass


def test_build_export_filename_formats_cleanly() -> None:
    dt = datetime(2026, 12, 16, 20, 45, 0, tzinfo=timezone.utc)
    assert build_export_filename("yoy_performance_trend", "csv", dt) == "yoy_performance_trend_20261216.csv"
    assert (
        build_export_filename("Executive Analytics Summary!", ".MD", dt)
        == "executive_analytics_summary_20261216.md"
    )
    assert build_export_filename("   ", "csv", dt) == "export_20261216.csv"


def test_csv_conversion_preserves_negative_numbers_and_neutralizes_formulas() -> None:
    df = pd.DataFrame(
        {
            "year": [2024, 2025, 2026],
            "department_name": ["Sales", "=CMD('calc')", " +SUM(A1:A2)"],
            "yoy_rating_delta": [None, -0.05, -0.125],
            "mixed_numeric_obj": pd.Series([Decimal("-0.05"), -1, "-cmd|'/C calc'!A0"], dtype=object),
            "notes": ["@evil", "\tmalicious", "\rpayload"],
        }
    )

    csv_bytes = dataframe_to_csv_bytes(df)
    assert isinstance(csv_bytes, bytes)
    decoded = csv_bytes.decode("utf-8")
    parsed = pd.read_csv(io.StringIO(decoded), keep_default_na=False)

    # Numeric negative values remain intact without leading apostrophe
    assert float(parsed.loc[1, "yoy_rating_delta"]) == pytest.approx(-0.05)
    assert float(parsed.loc[2, "yoy_rating_delta"]) == pytest.approx(-0.125)
    assert parsed.loc[0, "mixed_numeric_obj"] == "-0.05"
    assert parsed.loc[1, "mixed_numeric_obj"] == "-1"

    # String formula injection payloads are neutralized with a leading single quote
    assert parsed.loc[0, "department_name"] == "Sales"
    assert parsed.loc[1, "department_name"] == "'=CMD('calc')"
    assert parsed.loc[2, "department_name"] == "' +SUM(A1:A2)"
    assert parsed.loc[2, "mixed_numeric_obj"] == "'-cmd|'/C calc'!A0"
    assert parsed.loc[0, "notes"] == "'@evil"
    assert parsed.loc[1, "notes"] == "'\tmalicious"
    assert parsed.loc[2, "notes"] == "'\rpayload"


def test_sanitize_csv_cell_handles_non_strings_and_empty_values() -> None:
    assert sanitize_csv_cell(-0.05) == -0.05
    assert sanitize_csv_cell(Decimal("-12.34")) == Decimal("-12.34")
    assert sanitize_csv_cell("") == ""
    assert sanitize_csv_cell(None) is None
    assert sanitize_csv_cell("-1+1") == "'-1+1"


def test_dataframe_to_csv_bytes_handles_empty_and_none() -> None:
    assert dataframe_to_csv_bytes(None) == b""

    empty_df = pd.DataFrame(columns=["year", "department_name", "avg_rating", "yoy_rating_delta"])
    csv_bytes = dataframe_to_csv_bytes(empty_df)
    decoded = csv_bytes.decode("utf-8").strip()
    assert decoded == "year,department_name,avg_rating,yoy_rating_delta"


def test_dataframe_to_csv_bytes_supports_utf8_characters() -> None:
    df = pd.DataFrame([{"name": "José García — R&D", "delta": -0.05}])
    decoded = dataframe_to_csv_bytes(df).decode("utf-8")
    assert "José García — R&D" in decoded
    assert "-0.05" in decoded


def test_executive_summary_report_contents_and_empty_fallbacks() -> None:
    kpi = {
        "total_employees": 100000,
        "total_reviews": 100000,
        "avg_rating": 3.1548,
        "attrition_count": 16211,
        "attrition_rate": 16.21,
        "active_projects": 10,
    }
    attrition_df = pd.DataFrame(
        [
            {
                "department_name": "Sales",
                "headcount": 30000,
                "attrition_count": 6000,
                "attrition_rate": 20.0,
                "overtime_pct": 28.5,
                "avg_satisfaction": 2.75,
                "avg_work_life_balance": 2.81,
                "avg_environment_satisfaction": 2.68,
            }
        ]
    )
    bottlenecks_df = pd.DataFrame(
        [
            {
                "project_id": 6,
                "project_name": "AI Diagnostics | Phase 2",
                "status": "Active",
                "assigned_count": 4000,
                "avg_allocation_pct": 70.0,
                "review_count": 2000,
                "review_coverage_pct": 50.0,
                "bottleneck_indicator": "High Avg Allocation (>=64%)",
            }
        ]
    )
    ts = datetime(2026, 12, 16, 15, 0, 0, tzinfo=timezone.utc)
    md = build_executive_summary_markdown(
        kpi,
        attrition_df,
        bottlenecks_df,
        mode_label="Real MySQL Database Mode",
        generated_at=ts,
    )

    assert "# Executive Workforce Analytics Summary" in md
    assert "Real MySQL Database Mode" in md
    assert "2026-12-16 15:00:00 UTC" in md
    assert "100,000" in md
    assert "3.15 / 5.00" in md
    assert "16.21%" in md
    assert "not a predictive model" in md.lower()
    assert "AI Diagnostics \\| Phase 2" in md
    assert "Non-normal / flagged indicators: **1**" in md

    # Empty / None fallback handling
    empty_bytes = executive_summary_to_bytes(
        {"total_employees": None, "avg_rating": None},
        pd.DataFrame(),
        None,
        mode_label="[DEMO] Mock Mode",
        generated_at=ts,
    )
    empty_md = empty_bytes.decode("utf-8")
    assert "[DEMO] Mock Mode" in empty_md
    assert "_No records available._" in empty_md
    assert "0.00 / 5.00" in empty_md


def test_dashboard_ui_download_buttons_reuse_cached_data_without_extra_queries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All 6 download buttons render in mock/cached mode with zero extra AnalyticsManager calls."""
    tied_rows = pd.DataFrame(
        [
            {
                "department_name": "Research & Development",
                "employee_id": 2000 + i,
                "full_name": f"Performer {i:03d}",
                "review_count": 2,
                "avg_rating": 5.0,
                "rank_in_dept": 1,
            }
            for i in range(60)
        ]
    )

    mock_ana = MagicMock(wraps=MockAnalyticsManager())
    mock_ana.top_performers_summary.return_value = {"total_rows": 60, "rank_counts": {1: 60}}
    mock_ana.top_performers_by_department.side_effect = (
        lambda top_n=3, department=None, limit=None, offset=0: (
            tied_rows.iloc[offset : offset + limit].reset_index(drop=True)
            if limit is not None
            else tied_rows
        )
    )

    mock_emp = MockEmployeeManager()
    demo_state = shell.AppShellState(
        use_mock=True,
        mode_label="[DEMO] Mock Mode",
        initialized=True,
        connection_ok=False,
        employee_manager=mock_emp,
        project_manager=MagicMock(),
        review_manager=MagicMock(),
        analytics_manager=mock_ana,
    )
    demo_state.bind_authenticated_user(TEST_ADMIN_USER)

    import streamlit as st

    captured_downloads: dict[str, dict[str, object]] = {}
    orig_download_button = DeltaGenerator.download_button

    def _spy_download_button(self, label, data, file_name=None, mime=None, *args, **kwargs):
        captured_downloads[label] = {
            "data": data,
            "file_name": file_name,
            "mime": mime,
            "key": kwargs.get("key"),
        }
        return orig_download_button(self, label, data, file_name=file_name, mime=mime, *args, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "download_button", _spy_download_button)
    monkeypatch.setattr(
        st,
        "download_button",
        lambda label, data, file_name=None, mime=None, *args, **kwargs: _spy_download_button(
            st._main, label, data, file_name=file_name, mime=mime, *args, **kwargs
        ),
    )
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    at.session_state[shell.SESSION_STATE_KEY] = demo_state
    at.run()
    at.switch_page("pages/4_Analytics_Dashboard.py").run()

    assert not at.exception
    assert not at.error

    # Zero extra backend queries: every AnalyticsManager method called at most once
    assert mock_ana.kpi_summary.call_count == 1
    assert mock_ana.yoy_performance_trend.call_count == 1
    assert mock_ana.top_performers_summary.call_count == 1
    assert mock_ana.top_performers_by_department.call_count == 1
    assert mock_ana.attrition_risk_by_department.call_count == 1
    assert mock_ana.project_bottlenecks.call_count == 1
    assert mock_ana.employee_scd_history.call_count == 1

    # All 6 download buttons are present
    download_buttons = at.get("download_button")
    labels = {btn.label: btn for btn in download_buttons}
    expected_labels = {
        "Download Executive Summary",
        "Export YoY CSV",
        "Export Current Page CSV",
        "Export Attrition CSV",
        "Export Bottlenecks CSV",
        "Export Career History CSV",
    }
    assert expected_labels.issubset(labels.keys())
    assert expected_labels.issubset(captured_downloads.keys())

    # Top Performers CSV exports ONLY the bounded current page (25 rows), not all 60
    top_payload = captured_downloads["Export Current Page CSV"]["data"]
    assert isinstance(top_payload, bytes)
    top_csv = pd.read_csv(io.BytesIO(top_payload))
    assert len(top_csv) == 25
    assert {"Department", "Employee ID", "Employee", "Performance Rank"}.issubset(top_csv.columns)

    # Other CSV payloads parse cleanly and match filenames/MIME types
    assert captured_downloads["Export YoY CSV"]["mime"] == "text/csv"
    assert str(captured_downloads["Export YoY CSV"]["file_name"]).startswith("yoy_performance_trend_")
    assert captured_downloads["Download Executive Summary"]["mime"] == "text/markdown"
    assert str(captured_downloads["Download Executive Summary"]["file_name"]).endswith(".md")

    # Executive Summary contains expected demo metrics
    summary_payload = captured_downloads["Download Executive Summary"]["data"]
    assert isinstance(summary_payload, bytes)
    summary_text = summary_payload.decode("utf-8")
    assert "[DEMO] Mock Mode" in summary_text
    assert "Workforce & Review KPI Overview" in summary_text

    # When career history is empty, its export button is omitted cleanly
    at.text_input(key="dash_scd_emp_id").set_value("999999").run()
    assert not at.exception
    labels_after_empty_scd = {btn.label for btn in at.get("download_button")}
    assert "Export Career History CSV" not in labels_after_empty_scd
    assert "Download Executive Summary" in labels_after_empty_scd
