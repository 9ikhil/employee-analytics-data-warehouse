"""Tests for Milestone 5 Step 1: Streamlit application shell, state caching, and mode display."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from streamlit.testing.v1 import AppTest

from app import shell
from src.config import ConfigurationError, DatabaseConfig, load_config
from src.db_manager import DatabaseConnection, DatabaseError
from auth_support import login_demo

ROOT_DIR = Path(__file__).resolve().parent.parent
APP_ENTRY = str(ROOT_DIR / "app" / "streamlit_app.py")


def _all_rendered_text(at: AppTest) -> str:
    """Collect visible text elements rendered across main and sidebar regions."""
    parts: list[str] = []
    for attr in ("title", "header", "subheader", "markdown", "caption", "info", "success", "warning", "error", "text"):
        for elem in getattr(at, attr, []):
            parts.append(str(getattr(elem, "value", "")))
        for elem in getattr(at.sidebar, attr, []):
            parts.append(str(getattr(elem, "value", "")))
    return "\n".join(parts)


def test_shell_mock_mode_renders_home_and_caches_managers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock mode should initialize Mock*Managers once, avoid DB calls, and render Home / Overview."""
    DatabaseConnection.reset_instance()
    monkeypatch.setenv("USE_MOCK", "1")
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)

    call_count = {"get_managers": 0}
    real_get_managers = shell.get_managers

    def counting_get_managers(*, use_mock=None):
        call_count["get_managers"] += 1
        return real_get_managers(use_mock=use_mock)

    monkeypatch.setattr(shell, "get_managers", counting_get_managers)

    def fail_load_config(*args, **kwargs):
        raise AssertionError("load_config() should not be called in mock mode")

    monkeypatch.setattr(shell, "load_config", fail_load_config)

    at = AppTest.from_file(APP_ENTRY, default_timeout=15)
    at.run()
    login_demo(at)

    assert not at.exception
    assert not at.error
    assert call_count["get_managers"] == 1

    rendered = _all_rendered_text(at)
    assert "Employee Analytics & Workforce Management" in rendered
    assert "[DEMO] Demo Mode" in rendered
    assert "Changes are temporary" in rendered
    assert "Your workspace" in rendered
    for technical_term in ("OLTP", "OLAP", "employee_oltp", "employee_dwh", "DatabaseConnection"):
        assert technical_term not in rendered

    first_state = at.session_state[shell.SESSION_STATE_KEY]
    assert first_state.use_mock is True
    assert first_state.is_ready is True

    # Rerun must reuse cached session_state without calling get_managers again
    at.run()
    assert not at.exception
    assert call_count["get_managers"] == 1
    assert at.session_state[shell.SESSION_STATE_KEY] is first_state


def test_shell_real_mode_caches_connection_and_hides_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real mode initializes managers once, checks connection once, and never exposes credentials."""
    DatabaseConnection.reset_instance()
    secret_pw = "UltraSecretPassword!987"
    fake_cfg = DatabaseConfig(
        host="mock-mysql.internal",
        port=3306,
        user="app_reader",
        password=secret_pw,
        staging_schema="employee_staging",
        oltp_schema="employee_oltp",
        dwh_schema="employee_dwh",
        use_mock=False,
    )

    mock_db = MagicMock()
    mock_db.get_connection.return_value = MagicMock()
    calls = {"get_managers": 0}

    monkeypatch.setattr(shell, "should_use_mock", lambda: False)
    monkeypatch.setattr(shell, "load_config", lambda *a, **kw: fake_cfg)
    monkeypatch.setattr(shell.DatabaseConnection, "get_instance", classmethod(lambda cls, config=None: mock_db))

    def fake_get_managers(*, use_mock=None):
        calls["get_managers"] += 1
        return (MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock())

    monkeypatch.setattr(shell, "get_managers", fake_get_managers)

    at = AppTest.from_file(APP_ENTRY, default_timeout=15)
    at.run()

    assert not at.exception
    assert not at.error
    assert calls["get_managers"] == 1
    mock_db.get_connection.assert_called_once_with("oltp")

    rendered = _all_rendered_text(at)
    assert "Live Workspace" in rendered
    assert "mock-mysql.internal:3306" not in rendered
    assert "employee_oltp" not in rendered
    assert "employee_dwh" not in rendered
    assert secret_pw not in rendered

    # Subsequent rerun reuses cached AppShellState and does not reopen connection
    at.run()
    assert calls["get_managers"] == 1
    assert mock_db.get_connection.call_count == 1


def test_shell_handles_config_and_connection_errors_gracefully(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing configuration and MySQL failures render friendly errors without leaking secrets."""
    DatabaseConnection.reset_instance()
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    def raise_missing_cfg(*args, **kwargs):
        raise ConfigurationError("Missing required database configuration setting(s): DB_PASSWORD")

    monkeypatch.setattr(shell, "load_config", raise_missing_cfg)

    at = AppTest.from_file(APP_ENTRY, default_timeout=15)
    at.run()

    assert not at.exception
    assert len(at.error) >= 1
    rendered = _all_rendered_text(at)
    assert "Missing or Invalid Database Configuration" in rendered
    assert "DB_PASSWORD" in rendered
    assert "Employee Management" not in rendered
    assert at.session_state[shell.SESSION_STATE_KEY].is_ready is False

    # Now test DatabaseError redaction when password leaks into driver message
    leaked_secret = "LeakCheckSecret_42!"
    fake_cfg = DatabaseConfig(host="localhost", port=3306, user="root", password=leaked_secret)
    mock_db = MagicMock()
    mock_db.get_connection.side_effect = DatabaseError(f"Access denied with password '{leaked_secret}'")

    monkeypatch.setattr(shell, "load_config", lambda *a, **kw: fake_cfg)
    monkeypatch.setattr(
        shell,
        "get_managers",
        lambda use_mock=None: (MagicMock(), MagicMock(), MagicMock(), MagicMock(), MagicMock()),
    )
    monkeypatch.setattr(shell.DatabaseConnection, "get_instance", classmethod(lambda cls, config=None: mock_db))

    at2 = AppTest.from_file(APP_ENTRY, default_timeout=15)
    at2.run()

    assert not at2.exception
    assert len(at2.error) >= 1
    rendered = _all_rendered_text(at2)
    assert "MySQL Connection Failed" in rendered
    assert "database service is running and reachable" in rendered
    assert leaked_secret not in rendered
    assert "Access denied" not in rendered
    assert "Employee Management" not in rendered


@pytest.mark.parametrize(
    ("page_rel_path", "expected_heading", "expected_marker"),
    [
        ("pages/1_Employee_Management.py", "Employee Management", "Directory & Search"),
        ("pages/2_Project_Management.py", "Project Management", "Project Directory"),
        ("pages/3_Performance_Reviews.py", "Performance Reviews", "Review Directory"),
        ("pages/4_Analytics_Dashboard.py", "Analytics Dashboard", "KPI Overview"),
    ],
)
def test_multipage_navigation_to_placeholders_in_mock_mode(
    monkeypatch: pytest.MonkeyPatch,
    page_rel_path: str,
    expected_heading: str,
    expected_marker: str,
) -> None:
    """Switching from the shell entrypoint to every page in app/pages/ renders cleanly in mock mode."""
    monkeypatch.setattr(shell, "should_use_mock", lambda: True)
    at = AppTest.from_file(APP_ENTRY, default_timeout=15)
    at.run()
    login_demo(at)
    assert not at.exception

    at.switch_page(page_rel_path).run()

    assert not at.exception
    assert not at.error
    rendered = _all_rendered_text(at)
    assert expected_heading in rendered
    assert "[DEMO] Demo Mode" in rendered
    assert expected_marker.lower() in rendered.lower()


def test_live_real_mode_home_page_initializes_against_local_mysql(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify real-mode shell initialization against the live local MySQL server without DB mutations."""
    DatabaseConnection.reset_instance()
    try:
        cfg = load_config()
    except ConfigurationError as exc:
        pytest.skip(f"Local .env MySQL config not present: {exc}")

    monkeypatch.setenv("USE_MOCK", "0")
    monkeypatch.setattr(shell, "should_use_mock", lambda: False)

    at = AppTest.from_file(APP_ENTRY, default_timeout=20)
    try:
        at.run()
        assert not at.exception
        state = at.session_state[shell.SESSION_STATE_KEY]
        assert state.use_mock is False
        assert state.is_ready is True
        rendered = _all_rendered_text(at)
        assert "Live Workspace" in rendered
        assert cfg.password not in rendered
        assert not os.getenv("DB_PASSWORD") or os.getenv("DB_PASSWORD") not in rendered
    finally:
        DatabaseConnection.reset_instance()
