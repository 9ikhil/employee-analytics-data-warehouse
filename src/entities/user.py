"""Authenticated application identity stored in Streamlit session state."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: int
    username: str
    role: str
    employee_id: int | None = None
    is_demo: bool = False
