"""Unit tests for src/config.py, src/db_manager.py, and src/entities/*."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from mysql.connector import Error as MySQLError

from src.config import ConfigurationError, DatabaseConfig, load_config
from src.db_manager import DatabaseConnection, DatabaseError
from src.entities import Employee, Project, Review


@pytest.fixture(autouse=True)
def _reset_db_singleton():
    DatabaseConnection.reset_instance()
    yield
    DatabaseConnection.reset_instance()


# -----------------------------------------------------------------------------
# Config tests
# -----------------------------------------------------------------------------
def test_load_config_from_env_and_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DB_HOST", "127.0.0.1")
    monkeypatch.setenv("DB_PORT", "3307")
    monkeypatch.setenv("DB_USER", "test_user")
    monkeypatch.setenv("DB_PASSWORD", "super_secret_pw")
    monkeypatch.delenv("DB_NAME_STAGING", raising=False)
    monkeypatch.delenv("DB_NAME_OLTP", raising=False)
    monkeypatch.delenv("DB_NAME_DWH", raising=False)
    monkeypatch.setenv("USE_MOCK", "1")

    cfg = load_config(env_file=None)
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 3307
    assert cfg.user == "test_user"
    assert cfg.staging_schema == "employee_staging"
    assert cfg.oltp_schema == "employee_oltp"
    assert cfg.dwh_schema == "employee_dwh"
    assert cfg.use_mock is True
    assert cfg.schema_name("dwh") == "employee_dwh"
    assert "super_secret_pw" not in repr(cfg)


def test_config_validation_missing_or_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DB_USER", raising=False)
    monkeypatch.delenv("DB_PASSWORD", raising=False)
    with pytest.raises(ConfigurationError, match="DB_USER"):
        load_config(env_file=None)

    with pytest.raises(ConfigurationError, match="DB_PORT"):
        DatabaseConfig(host="localhost", port=99999, user="u", password="p")

    cfg = DatabaseConfig(host="localhost", port=3306, user="u", password="p")
    with pytest.raises(ConfigurationError, match="Unknown schema alias"):
        cfg.schema_name("unknown")


# -----------------------------------------------------------------------------
# DatabaseConnection Singleton & mocked DB tests
# -----------------------------------------------------------------------------
def test_singleton_behavior_and_subclass_independence() -> None:
    cfg = DatabaseConfig(host="localhost", port=3306, user="u", password="p")
    db1 = DatabaseConnection.get_instance(config=cfg)
    db2 = DatabaseConnection()
    assert db1 is db2

    class DummyManager(DatabaseConnection):
        pass

    mgr = DummyManager()
    assert isinstance(mgr, DummyManager)
    assert mgr is not db1
    assert mgr.db is db1


def test_connection_reuse_stale_reconnect_and_cleanup() -> None:
    cfg = DatabaseConfig(host="localhost", port=3306, user="u", password="secret_val")
    db = DatabaseConnection.get_instance(config=cfg)

    stale_conn = MagicMock()
    stale_conn.is_connected.return_value = False
    fresh_conn = MagicMock()
    fresh_conn.is_connected.return_value = True

    cursor = MagicMock()
    cursor.fetchall.return_value = [{"cnt": 3}]
    fresh_conn.cursor.return_value = cursor

    with patch("src.db_manager.mysql.connector.connect", side_effect=[stale_conn, fresh_conn]) as mock_connect:
        c1 = db.get_connection("oltp")
        assert c1 is stale_conn
        # Second call detects disconnected connection and opens fresh_conn
        c2 = db.get_connection("oltp")
        assert c2 is fresh_conn
        assert mock_connect.call_count == 2

        rows = db.execute_query("SELECT COUNT(*) AS cnt FROM Departments WHERE department_id > %s", (0,), schema="oltp")
        assert rows == [{"cnt": 3}]
        cursor.execute.assert_called_once_with(
            "SELECT COUNT(*) AS cnt FROM Departments WHERE department_id > %s", (0,)
        )
        cursor.close.assert_called_once()

    db.close_all()
    fresh_conn.close.assert_called_once()


def test_connection_and_write_error_handling_masks_password() -> None:
    cfg = DatabaseConfig(host="localhost", port=3306, user="u", password="NEVER_SHOW_THIS_PASSWORD")
    db = DatabaseConnection.get_instance(config=cfg)

    with patch("src.db_manager.mysql.connector.connect", side_effect=MySQLError("Access denied")):
        with pytest.raises(DatabaseError) as exc_info:
            db.get_connection("oltp")
        assert "NEVER_SHOW_THIS_PASSWORD" not in str(exc_info.value)
        assert "Unable to connect to MySQL" in str(exc_info.value)

    mock_conn = MagicMock()
    mock_conn.is_connected.return_value = True
    mock_cursor = MagicMock()
    mock_cursor.execute.side_effect = MySQLError("Constraint violation")
    mock_conn.cursor.return_value = mock_cursor

    with patch("src.db_manager.mysql.connector.connect", return_value=mock_conn):
        with pytest.raises(DatabaseError, match="Write operation failed"):
            db.execute_write("INSERT INTO Projects VALUES (%s)", (1,), schema="oltp")
        mock_conn.rollback.assert_called_once()
        mock_cursor.close.assert_called_once()


def test_thread_isolated_connections_per_schema() -> None:
    """Concurrent threads (e.g. Streamlit reruns) must not share one MySQL socket."""
    import threading

    cfg = DatabaseConfig(host="localhost", port=3306, user="u", password="p")
    db = DatabaseConnection.get_instance(config=cfg)

    conn_a, conn_b = MagicMock(), MagicMock()
    conn_a.is_connected.return_value = True
    conn_b.is_connected.return_value = True
    seen: list[object] = []

    with patch("src.db_manager.mysql.connector.connect", side_effect=[conn_a, conn_b]):
        c_main_1 = db.get_connection("dwh")
        c_main_2 = db.get_connection("dwh")
        assert c_main_1 is c_main_2

        t = threading.Thread(target=lambda: seen.append(db.get_connection("dwh")))
        t.start()
        t.join()
        assert len(seen) == 1
        assert seen[0] is not c_main_1

    db.close_all()
    conn_a.close.assert_called_once()
    conn_b.close.assert_called_once()


# -----------------------------------------------------------------------------
# Entity tests
# -----------------------------------------------------------------------------
def test_employee_entity_validation_and_serialization() -> None:
    emp = Employee(
        first_name="Jane",
        last_name="Doe",
        department_id=2,
        job_role="Research Scientist",
        job_level=2,
        monthly_income=6200.50,
        hire_date="2024-03-15",
    )
    assert emp.hire_date == date(2024, 3, 15)
    assert emp.full_name == "Jane Doe"
    assert emp.to_dict()["department_id"] == 2

    with pytest.raises(ValueError, match="first_name"):
        Employee("", "Doe", 1, "Manager", 3, 5000, "2024-01-01")
    with pytest.raises(ValueError, match="job_level"):
        Employee("Jane", "Doe", 1, "Manager", 6, 5000, "2024-01-01")
    with pytest.raises(ValueError, match="monthly_income"):
        Employee("Jane", "Doe", 1, "Manager", 3, -100, "2024-01-01")
    with pytest.raises(ValueError, match="age"):
        Employee("Jane", "Doe", 1, "Manager", 3, 5000, "2024-01-01", age=15)
    with pytest.raises(ValueError, match="attrition"):
        Employee("Jane", "Doe", 1, "Manager", 3, 5000, "2024-01-01", attrition="X")


def test_project_entity_validation_and_serialization() -> None:
    proj = Project(
        project_name="Analytics Platform",
        department_id=2,
        start_date="2025-01-01",
        end_date="2025-12-31",
        budget=150000.0,
    )
    assert proj.start_date == date(2025, 1, 1)
    assert proj.to_dict()["status"] == "Active"

    with pytest.raises(ValueError, match="end_date"):
        Project("Bad Dates", 1, "2025-06-01", end_date="2025-01-01")
    with pytest.raises(ValueError, match="status"):
        Project("Bad Status", 1, "2025-01-01", status="Paused")
    with pytest.raises(ValueError, match="budget"):
        Project("Bad Budget", 1, "2025-01-01", budget=-1.0)


def test_review_entity_validation_and_ratings() -> None:
    rev = Review(
        employee_id=35,
        project_id=None,
        review_date="2025-11-15",
        performance_rating=4,
        job_satisfaction=3,
        work_life_balance=4,
        environment_satisfaction=3,
    )
    assert rev.review_date == date(2025, 11, 15)
    assert rev.to_dict()["project_id"] is None

    with pytest.raises(ValueError, match="performance_rating"):
        Review(35, "2025-11-15", 6, 3, 3, 3)
    with pytest.raises(ValueError, match="job_satisfaction"):
        Review(35, "2025-11-15", 4, 5, 3, 3)
    with pytest.raises(ValueError, match="work_life_balance"):
        Review(35, "2025-11-15", 4, 3, 0, 3)
    with pytest.raises(ValueError, match="environment_satisfaction"):
        Review(35, "2025-11-15", 4, 3, 3, 5)


@pytest.mark.skipif(not Path(".env").exists(), reason="Local .env required for live MySQL check")
def test_live_database_connection_singleton_query() -> None:
    db = DatabaseConnection.get_instance()
    rows = db.execute_query("SELECT COUNT(*) AS cnt FROM Dim_Department", schema="dwh")
    assert rows == [{"cnt": 3}]
    db.close_all()


def test_execute_query_closes_implicit_read_snapshot() -> None:
    cfg = DatabaseConfig(host="localhost", port=3306, user="root", password="secret")
    db = DatabaseConnection(config=cfg)

    cur = MagicMock()
    cur.fetchall.return_value = [{"cnt": 1}]
    conn = MagicMock()
    conn.is_connected.return_value = True
    conn.in_transaction = False
    conn.cursor.return_value = cur

    def _mark_in_tx(*_args: object, **_kwargs: object) -> None:
        conn.in_transaction = True

    cur.execute.side_effect = _mark_in_tx

    with patch("src.db_manager.mysql.connector.connect", return_value=conn):
        rows = db.execute_query("SELECT COUNT(*) AS cnt FROM Departments", schema="oltp")
        assert rows == [{"cnt": 1}]
        conn.rollback.assert_called_once()

        # When a caller already has an active transaction, execute_query must not roll it back.
        conn.rollback.reset_mock()
        conn.in_transaction = True
        db.execute_query("SELECT COUNT(*) AS cnt FROM Departments", schema="oltp")
        conn.rollback.assert_not_called()

    db.close_all()
