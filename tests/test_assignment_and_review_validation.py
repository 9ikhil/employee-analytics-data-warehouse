"""Focused tests for ProjectManager.assign_employee and ReviewManager date validation."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.config import DatabaseConfig
from src.db_manager import DatabaseConnection
from src.entities import Employee, Project, Review
from src.factory import get_managers
from src.managers import ProjectManager, ReviewManager
from auth_support import TEST_ADMIN_USER


@pytest.fixture(autouse=True)
def _reset_singleton():
    DatabaseConnection.reset_instance()
    yield
    DatabaseConnection.reset_instance()


def _init_dummy_db() -> DatabaseConnection:
    return DatabaseConnection.get_instance(
        config=DatabaseConfig(host="localhost", port=3306, user="u", password="p")
    )


def _mock_assign_db(
    db: DatabaseConnection,
    emp_row: dict | None,
    proj_row: dict | None,
    existing_assignments: list[dict],
    lastrowid: int = 501,
):
    mock_conn = MagicMock()
    mock_conn.is_connected.return_value = True
    mock_cursor = MagicMock()
    mock_cursor.fetchone.side_effect = [emp_row, proj_row]
    mock_cursor.fetchall.return_value = existing_assignments
    mock_cursor.lastrowid = lastrowid
    mock_conn.cursor.return_value = mock_cursor
    return patch.object(db, "get_connection", return_value=mock_conn), mock_conn, mock_cursor


# -----------------------------------------------------------------------------
# Assignment validation tests (Real ProjectManager with mocked DB)
# -----------------------------------------------------------------------------
def test_assign_employee_valid_and_non_overlapping_allowed() -> None:
    db = _init_dummy_db()
    mgr = ProjectManager(current_user=TEST_ADMIN_USER)
    emp = {"employee_id": 10, "hire_date": date(2023, 1, 1)}
    proj = {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": date(2026, 12, 31), "status": "Active"}
    existing = [{"assignment_id": 1, "assigned_date": date(2024, 1, 1), "end_date": date(2024, 6, 30)}]

    ctx, conn, cur = _mock_assign_db(db, emp, proj, existing, lastrowid=777)
    with ctx:
        aid = mgr.assign_employee(
            10, 2, "Contributor", 50.0, assigned_date="2024-07-01", end_date="2024-12-31"
        )
    assert aid == 777
    conn.commit.assert_called_once()
    cur.close.assert_called_once()


@pytest.mark.parametrize(
    ("emp_row", "proj_row", "existing", "start", "end", "err_match"),
    [
        (None, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": None, "status": "Active"}, [], "2024-02-01", None, "nonexistent employee"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, None, [], "2024-02-01", None, "nonexistent project"),
        ({"employee_id": 1, "hire_date": date(2024, 6, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": None, "status": "Active"}, [], "2024-03-01", None, "hire_date"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 6, 1), "end_date": date(2025, 6, 1), "status": "Active"}, [], "2024-03-01", None, "project start_date"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": date(2025, 6, 1), "status": "Active"}, [], "2025-07-01", None, "project end_date"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": date(2025, 6, 1), "status": "Active"}, [], "2025-01-01", "2025-08-01", "assignment end_date"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": date(2025, 6, 1), "status": "Completed"}, [], "2024-03-01", "2024-09-01", "Completed"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": date(2025, 6, 1), "status": "Cancelled"}, [], "2024-03-01", "2024-09-01", "Cancelled"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": None, "status": "Active"}, [{"assignment_id": 1, "assigned_date": date(2024, 3, 1), "end_date": date(2024, 9, 1)}], "2024-06-01", "2024-12-01", "overlaps"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": None, "status": "Active"}, [{"assignment_id": 1, "assigned_date": date(2024, 3, 1), "end_date": None}], "2025-01-01", "2025-06-01", "overlaps"),
        ({"employee_id": 1, "hire_date": date(2020, 1, 1)}, {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": None, "status": "Active"}, [{"assignment_id": 1, "assigned_date": date(2024, 3, 1), "end_date": date(2024, 9, 1)}], "2024-01-15", None, "overlaps"),
    ],
)
def test_assign_employee_rejects_invalid_and_overlapping_cases(
    emp_row, proj_row, existing, start, end, err_match
) -> None:
    db = _init_dummy_db()
    mgr = ProjectManager(current_user=TEST_ADMIN_USER)
    ctx, conn, _ = _mock_assign_db(db, emp_row, proj_row, existing)
    with ctx:
        with pytest.raises(ValueError, match=err_match):
            mgr.assign_employee(1, 2, "Contributor", 50.0, assigned_date=start, end_date=end)
    conn.rollback.assert_called_once()
    conn.commit.assert_not_called()


def test_assign_employee_prior_closed_vs_open_existing_allowed() -> None:
    db = _init_dummy_db()
    mgr = ProjectManager(current_user=TEST_ADMIN_USER)
    emp = {"employee_id": 1, "hire_date": date(2020, 1, 1)}
    proj = {"project_id": 2, "start_date": date(2024, 1, 1), "end_date": None, "status": "Active"}
    # Existing open-ended assignment starts 2025-01-01; non-overlapping past interval ends 2024-12-31
    existing = [{"assignment_id": 1, "assigned_date": date(2025, 1, 1), "end_date": None}]

    ctx, conn, _ = _mock_assign_db(db, emp, proj, existing, lastrowid=888)
    with ctx:
        aid = mgr.assign_employee(
            1, 2, "Contributor", 40.0, assigned_date="2024-02-01", end_date="2024-12-31"
        )
    assert aid == 888
    conn.commit.assert_called_once()


# -----------------------------------------------------------------------------
# Review date validation tests (Real ReviewManager with mocked DB)
# -----------------------------------------------------------------------------
def test_review_manager_submit_and_update_date_validation() -> None:
    db = _init_dummy_db()
    mgr = ReviewManager(current_user=TEST_ADMIN_USER)
    emp_row = {"employee_id": 10, "hire_date": date(2022, 6, 15)}

    # Valid submit
    with patch.object(db, "execute_query", return_value=[emp_row]), patch.object(
        db, "execute_write", return_value=101
    ):
        rid = mgr.submit_review(Review(10, "2024-05-01", 4, 3, 3, 4))
        assert rid == 101

    # Nonexistent employee
    with patch.object(db, "execute_query", return_value=[]):
        with pytest.raises(ValueError, match="nonexistent employee"):
            mgr.submit_review(Review(999999, "2024-05-01", 4, 3, 3, 4))

    # Before hire_date, before 2015-01-01, and after 2035-12-31
    with patch.object(db, "execute_query", return_value=[emp_row]):
        with pytest.raises(ValueError, match="hire_date"):
            mgr.submit_review(Review(10, "2022-06-14", 4, 3, 3, 4))
        with pytest.raises(ValueError, match="Dim_Date"):
            mgr.submit_review(Review(10, "2014-12-31", 4, 3, 3, 4))
        with pytest.raises(ValueError, match="Dim_Date"):
            mgr.submit_review(Review(10, "2036-01-01", 4, 3, 3, 4))

    # update_review() applies the same date checks
    existing_rev = {
        "review_id": 101,
        "employee_id": 10,
        "employee_name": "Jane Doe",
        "project_id": None,
        "project_name": None,
        "review_date": date(2024, 5, 1),
        "performance_rating": 4,
        "job_satisfaction": 3,
        "work_life_balance": 3,
        "environment_satisfaction": 4,
        "reviewer_comments": "",
    }
    for bad_date, match in (
        ("2022-01-01", "hire_date"),
        ("2014-12-31", "Dim_Date"),
        ("2036-01-01", "Dim_Date"),
    ):
        with patch.object(db, "execute_query", side_effect=[[existing_rev], [emp_row]]):
            with pytest.raises(ValueError, match=match):
                mgr.update_review(101, review_date=bad_date)

    # Valid update_review()
    with patch.object(db, "execute_query", side_effect=[[existing_rev], [emp_row]]), patch.object(
        db, "execute_write", return_value=0
    ) as mock_write:
        db._last_rowcount = 1
        assert mgr.update_review(101, review_date="2025-01-15") is True
        mock_write.assert_called_once()


# -----------------------------------------------------------------------------
# Mock manager parity tests (no DB touch)
# -----------------------------------------------------------------------------
def test_mock_managers_enforce_assignment_and_review_validation_parity() -> None:
    emp_m, proj_m, rev_m, _, _ = get_managers(use_mock=True, current_user=TEST_ADMIN_USER)

    # Mock assignment validations
    with pytest.raises(ValueError, match="nonexistent employee"):
        proj_m.assign_employee(99999, 901, "Dev", 50.0, assigned_date="2024-01-01")
    with pytest.raises(ValueError, match="nonexistent project"):
        proj_m.assign_employee(9001, 99999, "Dev", 50.0, assigned_date="2024-01-01")
    with pytest.raises(ValueError, match="Completed"):
        proj_m.assign_employee(9003, 903, "Lead", 50.0, assigned_date="2023-01-01")
    with pytest.raises(ValueError, match="hire_date"):
        proj_m.assign_employee(9002, 901, "Dev", 50.0, assigned_date="2020-01-01")  # hired 2021-07-01
    with pytest.raises(ValueError, match="overlaps"):
        # 9001 already has open-ended assignment on 901 starting 2023-02-01
        proj_m.assign_employee(9001, 901, "Lead", 25.0, assigned_date="2024-01-01")

    # Non-overlapping prior assignment on 901 (before 2023-02-01, after proj start 2023-01-15) allowed
    aid = proj_m.assign_employee(
        9001, 901, "Advisor", 20.0, assigned_date="2023-01-16", end_date="2023-01-31"
    )
    assert aid > 0

    # Mock review date validations
    with pytest.raises(ValueError, match="nonexistent employee"):
        rev_m.submit_review(Review(99999, "2024-06-01", 4, 3, 3, 3))
    with pytest.raises(ValueError, match="hire_date"):
        rev_m.submit_review(Review(9001, "2020-01-01", 4, 3, 3, 3))  # hired 2020-03-15
    with pytest.raises(ValueError, match="Dim_Date"):
        rev_m.submit_review(Review(9001, "2014-12-31", 4, 3, 3, 3))
    with pytest.raises(ValueError, match="Dim_Date"):
        rev_m.submit_review(Review(9001, "2036-01-01", 4, 3, 3, 3))
    with pytest.raises(ValueError, match="hire_date"):
        rev_m.update_review(1, review_date="2020-01-01")
    assert rev_m.update_review(1, review_date="2024-12-01") is True


# -----------------------------------------------------------------------------
# Isolated live MySQL integration test (temporary employee & project, cleaned up)
# -----------------------------------------------------------------------------
@pytest.mark.skipif(not Path(".env").exists(), reason="Local .env required for live MySQL verification")
def test_live_isolated_assignment_and_review_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USE_MOCK", "0")
    emp_m, proj_m, rev_m, _, _ = get_managers(current_user=TEST_ADMIN_USER)

    temp_emp_id: int | None = None
    temp_proj_id: int | None = None
    try:
        temp_emp_id = emp_m.add_employee(
            Employee(
                first_name="Isolated",
                last_name="Validator",
                department_id=2,
                job_role="Research Scientist",
                job_level=2,
                monthly_income=6100.0,
                hire_date=date(2024, 6, 1),
            ),
            sync_dwh=False,
        )
        temp_proj_id = proj_m.create_project(
            Project(
                project_name="[TEST] Isolated Validation Project",
                department_id=2,
                start_date=date(2024, 1, 1),
                end_date=date(2026, 12, 31),
                status="Active",
                budget=50000.0,
            )
        )

        # Reject before hire_date
        with pytest.raises(ValueError, match="hire_date"):
            proj_m.assign_employee(temp_emp_id, temp_proj_id, "Dev", 50.0, assigned_date="2024-03-01")

        # Valid assignment [2024-07-01 .. 2024-12-31]
        a1 = proj_m.assign_employee(
            temp_emp_id, temp_proj_id, "Dev", 50.0, assigned_date="2024-07-01", end_date="2024-12-31"
        )
        assert a1 > 0

        # Reject overlapping
        with pytest.raises(ValueError, match="overlaps"):
            proj_m.assign_employee(
                temp_emp_id, temp_proj_id, "Dev", 50.0, assigned_date="2024-10-01", end_date="2025-03-01"
            )

        # Allow non-overlapping subsequent interval
        a2 = proj_m.assign_employee(
            temp_emp_id, temp_proj_id, "Lead", 60.0, assigned_date="2025-01-01", end_date="2025-06-30"
        )
        assert a2 > a1

        # Reject review before hire_date and outside Dim_Date
        with pytest.raises(ValueError, match="hire_date"):
            rev_m.submit_review(Review(temp_emp_id, "2024-05-15", 4, 3, 3, 3))
        with pytest.raises(ValueError, match="Dim_Date"):
            rev_m.submit_review(Review(temp_emp_id, "2036-01-01", 4, 3, 3, 3))

        # Valid review & valid/invalid update
        rid = rev_m.submit_review(
            Review(temp_emp_id, "2025-03-15", 4, 3, 4, 3, project_id=temp_proj_id)
        )
        assert rid > 0
        with pytest.raises(ValueError, match="hire_date"):
            rev_m.update_review(rid, review_date="2024-01-01")
        assert rev_m.update_review(rid, review_date="2025-04-01") is True
    finally:
        if temp_emp_id is not None:
            emp_m.execute_write("DELETE FROM Reviews WHERE employee_id = %s", (temp_emp_id,), schema="oltp")
            emp_m.execute_write("DELETE FROM Assignments WHERE employee_id = %s", (temp_emp_id,), schema="oltp")
            emp_m.delete_employee(temp_emp_id)
        if temp_proj_id is not None:
            emp_m.execute_write("DELETE FROM Projects WHERE project_id = %s", (temp_proj_id,), schema="oltp")
