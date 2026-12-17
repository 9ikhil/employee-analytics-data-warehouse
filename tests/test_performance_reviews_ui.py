"""Tests for Milestone 5 Step 4: Performance Reviews UI, filters, validation, and mock parity."""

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
from src.entities.review import Review
from src.factory import get_managers
from src.managers.review_manager import ReviewManager
from auth_support import TEST_ADMIN_USER, bind_test_user, login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


def test_review_manager_date_filter_sql_and_mock_project_validation() -> None:
    DatabaseConnection.reset_instance()
    db = DatabaseConnection.get_instance(
        DatabaseConfig(host="localhost", port=3306, user="u", password="p", use_mock=False)
    )
    mgr = ReviewManager(current_user=TEST_ADMIN_USER)
    with patch.object(db, "execute_query", return_value=[]) as mock_q:
        mgr.list_reviews(
            employee_id=35,
            project_id=6,
            limit=25,
            offset=50,
            start_date="2020-01-01",
            end_date="2025-12-31",
        )
        sql = mock_q.call_args.args[0]
        params = mock_q.call_args.kwargs["params"]
        assert "r.employee_id = %s" in sql
        assert "r.project_id = %s" in sql
        assert "r.review_date >= %s" in sql
        assert "r.review_date <= %s" in sql
        assert "LIMIT %s OFFSET %s" in sql
        assert params == (35, 6, date(2020, 1, 1), date(2025, 12, 31), 25, 50)

    with pytest.raises(ValueError, match="end_date"):
        mgr.list_reviews(start_date="2025-05-01", end_date="2025-01-01")

    # Entity invalid ratings
    for bad_args in (
        (9001, "2024-06-01", 6, 3, 3, 3),
        (9001, "2024-06-01", 0, 3, 3, 3),
        (9001, "2024-06-01", 4, 5, 3, 3),
        (9001, "2024-06-01", 4, 3, 0, 3),
        (9001, "2024-06-01", 4, 3, 3, 5),
    ):
        with pytest.raises(ValueError, match="must be between"):
            Review(*bad_args)

    # MockReviewManager validates optional project_id existence consistently
    _, _, mock_rev_mgr, _, _ = get_managers(use_mock=True, current_user=TEST_ADMIN_USER)
    with pytest.raises(ValueError, match="nonexistent project_id"):
        mock_rev_mgr.submit_review(Review(9001, "2024-06-01", 4, 3, 3, 3, project_id=999999))
    with pytest.raises(ValueError, match="nonexistent project_id"):
        mock_rev_mgr.update_review(1, project_id=999999)


def test_review_ui_directory_pagination_and_filters_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/3_Performance_Reviews.py").run()

    assert not at.exception
    assert not at.error
    # Starts with 4 [DEMO] reviews
    assert len(at.dataframe[0].value) == 4
    assert "Review ID" in at.dataframe[0].value.columns
    assert all("_" not in column for column in at.dataframe[0].value.columns)

    # Filter by Employee ID 9001
    at.text_input(key="rev_dir_emp").set_value("9001").run()
    assert len(at.dataframe[0].value) == 1
    assert int(at.dataframe[0].value.iloc[0]["Employee ID"]) == 9001

    # Filter by Project 901 (BioSensor Analytics -> reviews 1 and 4)
    at.text_input(key="rev_dir_emp").set_value("")
    at.selectbox(key="rev_dir_proj").set_value(901).run()
    assert set(at.dataframe[0].value["Review ID"].tolist()) == {1, 4}

    # Filter by date range (2025 only -> review 4)
    at.checkbox(key="rev_dir_use_dates").set_value(True).run()
    at.date_input(key="rev_dir_start_date").set_value(date(2025, 1, 1))
    at.date_input(key="rev_dir_end_date").set_value(date(2025, 12, 31)).run()
    assert list(at.dataframe[0].value["Review ID"]) == [4]

    # Empty state when filter matches nothing
    at.text_input(key="rev_dir_emp").set_value("999999").run()
    assert any("No performance reviews match" in str(i.value) for i in at.info)


def test_review_ui_submission_validation_and_updates_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    at.run()
    login_demo(at)
    at.switch_page("pages/3_Performance_Reviews.py").run()

    # Employee search helper inside Submit Review expander
    at.text_input(key="sub_rev_emp_search").set_value("Carter").run()
    assert not at.exception

    # Reject review before hire_date (9001 hired 2020-03-15)
    at.number_input(key="sub_rev_emp_id").set_value(9001).run()
    at.date_input(key="sub_rev_date").set_value(date(2020, 1, 15))
    next(b for b in at.button if b.label == "Submit Review").click().run()
    assert not at.exception
    assert any("cannot be before the employee's hire date" in str(e.value) for e in at.error)

    # Reject review dates outside the supported range
    at.date_input(key="sub_rev_date").set_value(date(2014, 12, 31))
    next(b for b in at.button if b.label == "Submit Review").click().run()
    assert any("Review dates must be between" in str(e.value) for e in at.error)

    at.date_input(key="sub_rev_date").set_value(date(2036, 1, 1))
    next(b for b in at.button if b.label == "Submit Review").click().run()
    assert any("Review dates must be between" in str(e.value) for e in at.error)

    # Reject nonexistent employee
    at.number_input(key="sub_rev_emp_id").set_value(999999).run()
    at.date_input(key="sub_rev_date").set_value(date(2025, 5, 1))
    next(b for b in at.button if b.label == "Submit Review").click().run()
    assert any("nonexistent employee" in str(e.value) for e in at.error)

    # Valid submission without an associated project
    at.number_input(key="sub_rev_emp_id").set_value(9001).run()
    at.selectbox(key="sub_rev_proj").set_value(0)
    at.date_input(key="sub_rev_date").set_value(date(2025, 6, 15))
    at.number_input(key="sub_rev_perf").set_value(5)
    at.number_input(key="sub_rev_job_sat").set_value(4)
    at.number_input(key="sub_rev_wlb").set_value(4)
    at.number_input(key="sub_rev_env_sat").set_value(3)
    at.text_area(key="sub_rev_comments").set_value("[DEMO] Excellent mid-year milestone")
    next(b for b in at.button if b.label == "Submit Review").click().run()

    assert not at.exception
    assert any("Review ID 5" in str(s.value) and "No Project" in str(s.value) for s in at.success)

    # Inspect & Update Review ID 5 (read-only ID & employee, project changed from NULL -> 901)
    at.number_input(key="rev_detail_lookup_id").set_value(5)
    at.button(key="rev_detail_load_btn").click().run()
    assert not at.exception
    assert at.text_input(key="upd_rev_ro_id_5").disabled is True
    assert at.text_input(key="upd_rev_ro_emp_5").disabled is True

    # Invalid update date before hire_date rejected
    at.date_input(key="upd_rev_date_5").set_value(date(2019, 1, 1))
    next(b for b in at.button if b.label == "Save Review Updates").click().run()
    assert any("cannot be before the employee's hire date" in str(e.value) for e in at.error)

    # Valid update setting project_id=901 and rating=4
    at.selectbox(key="upd_rev_proj_5").set_value(901)
    at.date_input(key="upd_rev_date_5").set_value(date(2025, 6, 20))
    at.number_input(key="upd_rev_perf_5").set_value(4)
    next(b for b in at.button if b.label == "Save Review Updates").click().run()
    assert any("Review 5 updated" in str(s.value) for s in at.success)

    rev_mgr = at.session_state[shell.SESSION_STATE_KEY].review_manager
    updated = rev_mgr.get_review(5)
    assert updated["project_id"] == 901
    assert updated["performance_rating"] == 4


def test_live_review_ui_and_isolated_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    DatabaseConnection.reset_instance()
    try:
        load_config()
    except ConfigurationError as exc:
        pytest.skip(f"Local .env MySQL config not present: {exc}")

    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    at = AppTest.from_file(APP_ENTRY, default_timeout=25)
    temp_emp_id: int | None = None
    emp_mgr = None
    rev_mgr = None
    try:
        at.run()
        bind_test_user(at)
        at.switch_page("pages/3_Performance_Reviews.py").run()
        assert not at.exception
        assert not at.error

        # Directory paginates to 25 rows out of 100k seeded reviews, and Next Page advances offset cleanly
        first_page_ids = set(at.dataframe[0].value["review_id"].tolist())
        assert len(first_page_ids) == 25
        at.button(key="rev_dir_next").click().run()
        second_page_ids = set(at.dataframe[0].value["review_id"].tolist())
        assert len(second_page_ids) == 25
        assert first_page_ids.isdisjoint(second_page_ids)

        state = at.session_state[shell.SESSION_STATE_KEY]
        emp_mgr = state.employee_manager
        rev_mgr = state.review_manager

        temp_emp_id = emp_mgr.add_employee(
            Employee(
                first_name="TempRev",
                last_name="Reviewer",
                department_id=2,
                job_role="Research Scientist",
                job_level=2,
                monthly_income=6200.0,
                hire_date=date(2024, 3, 1),
            ),
            sync_dwh=False,
        )

        # Submit No-Project review via UI for isolated temp employee
        at.number_input(key="sub_rev_emp_id").set_value(temp_emp_id).run()
        at.selectbox(key="sub_rev_proj").set_value(0)
        at.date_input(key="sub_rev_date").set_value(date(2025, 5, 10))
        at.number_input(key="sub_rev_perf").set_value(4)
        at.text_area(key="sub_rev_comments").set_value("Temp UI review verification")
        next(b for b in at.button if b.label == "Submit Review").click().run()
        assert not at.exception
        assert any("Submitted Review ID" in str(s.value) and "No Project (NULL)" in str(s.value) for s in at.success)

        saved_df = rev_mgr.list_reviews(employee_id=temp_emp_id, limit=5)
        assert len(saved_df) == 1
        assert saved_df.iloc[0]["project_id"] is None or str(saved_df.iloc[0]["project_id"]) == "nan"
    finally:
        if rev_mgr is not None and temp_emp_id is not None:
            rev_mgr.execute_write("DELETE FROM Reviews WHERE employee_id = %s", (temp_emp_id,), schema="oltp")
        if emp_mgr is not None and temp_emp_id is not None:
            emp_mgr.delete_employee(temp_emp_id)
        DatabaseConnection.reset_instance()
