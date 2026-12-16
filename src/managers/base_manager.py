"""Base data-access manager inheriting DatabaseConnection safely."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Sequence

import pandas as pd

from src.db_manager import DatabaseConnection
from src.entities.user import AuthenticatedUser

logger = logging.getLogger(__name__)


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert Decimal values to float for clean pandas/Plotly interoperability."""
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in row.items()}


class BaseManager(DatabaseConnection):
    """Shared DAL base class providing query, DataFrame, write, and procedure helpers."""

    def __init__(self, current_user: AuthenticatedUser | None = None) -> None:
        super().__init__()
        self.current_user = current_user

    def set_current_user(self, current_user: AuthenticatedUser | None) -> None:
        """Bind the authenticated principal used by manager permission guards."""
        self.current_user = current_user

    def fetch_all(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] | None = None,
        schema: str = "oltp",
    ) -> list[dict[str, Any]]:
        """Execute a parameterized SELECT query and return a list of row dicts."""
        return self.db.execute_query(sql, params=params, schema=schema)

    def fetch_one(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] | None = None,
        schema: str = "oltp",
    ) -> dict[str, Any] | None:
        """Execute a parameterized SELECT query and return the first row or None."""
        rows = self.db.execute_query(sql, params=params, schema=schema)
        return rows[0] if rows else None

    def fetch_df(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] | None = None,
        schema: str = "oltp",
        columns: Sequence[str] | None = None,
    ) -> pd.DataFrame:
        """Execute a parameterized SELECT query and return results as a DataFrame."""
        rows = self.db.execute_query(sql, params=params, schema=schema)
        if not rows:
            return pd.DataFrame(columns=list(columns) if columns is not None else None)
        return pd.DataFrame([_normalize_row(r) for r in rows])

    def execute_write(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] | None = None,
        schema: str = "oltp",
    ) -> int:
        """Delegate parameterized write execution to the shared Singleton."""
        return self.db.execute_write(sql, params=params, schema=schema)

    def call_procedure(
        self,
        name: str,
        args: Sequence[Any] = (),
        schema: str = "oltp",
    ) -> list[dict[str, Any]]:
        """Delegate stored-procedure execution to the shared Singleton."""
        return self.db.call_procedure(name, args=args, schema=schema)
