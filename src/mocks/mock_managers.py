"""Demonstration mock managers for USE_MOCK=1 mode without a live MySQL DB.

All returned records are clearly labeled as demonstration fixtures and never
imitate live 100k-row warehouse outputs.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from src.entities._helpers import (
    coerce_date,
    validate_assignment_inputs,
    validate_assignment_rules,
    validate_review_dates,
)
from src.entities.employee import Employee
from src.entities.project import VALID_PROJECT_STATUSES, Project
from src.entities.review import Review
from src.managers.employee_manager import DepartmentChangeResult
from src.managers.auth_manager import hash_password, verify_password
from src.permissions import (
    AuthenticationError,
    requires_any_permission,
    requires_permission,
)
from src.entities.user import AuthenticatedUser


class _DemoStore:
    """In-memory demonstration dataset shared across mock managers."""

    def __init__(self) -> None:
        self.auth_users: list[dict[str, Any]] = [
            {
                "user_id": 1,
                "username": "[DEMO] admin",
                "role_name": "admin",
                "employee_id": None,
                "is_active": True,
                "created_at": "Demo session",
                "last_login_at": None,
                "password_hash": None,
                "is_demo": True,
            },
            {
                "user_id": 2,
                "username": "[DEMO] hr",
                "role_name": "hr",
                "employee_id": None,
                "is_active": True,
                "created_at": "Demo session",
                "last_login_at": None,
                "password_hash": None,
                "is_demo": True,
            },
            {
                "user_id": 3,
                "username": "[DEMO] project-manager",
                "role_name": "project_manager",
                "employee_id": None,
                "is_active": True,
                "created_at": "Demo session",
                "last_login_at": None,
                "password_hash": None,
                "is_demo": True,
            },
            {
                "user_id": 4,
                "username": "[DEMO] analyst",
                "role_name": "analyst",
                "employee_id": None,
                "is_active": True,
                "created_at": "Demo session",
                "last_login_at": None,
                "password_hash": None,
                "is_demo": True,
            },
        ]
        self.departments: list[dict[str, Any]] = [
            {"department_id": 1, "department_name": "Human Resources"},
            {"department_id": 2, "department_name": "Research & Development"},
            {"department_id": 3, "department_name": "Sales"},
        ]
        self._dept_map = {d["department_id"]: d["department_name"] for d in self.departments}

        self.employees: list[dict[str, Any]] = [
            {
                "employee_id": 9001,
                "first_name": "[DEMO] Alice",
                "last_name": "Carter",
                "age": 34,
                "gender": "Female",
                "marital_status": "Married",
                "education": 4,
                "job_role": "Research Scientist",
                "job_level": 3,
                "monthly_income": 9400.0,
                "hire_date": date(2020, 3, 15),
                "years_at_company": 5,
                "attrition": "N",
                "overtime": "N",
                "department_id": 2,
                "department_name": "Research & Development",
                "manager_id": None,
            },
            {
                "employee_id": 9002,
                "first_name": "[DEMO] Brian",
                "last_name": "Nguyen",
                "age": 29,
                "gender": "Male",
                "marital_status": "Single",
                "education": 3,
                "job_role": "Sales Executive",
                "job_level": 2,
                "monthly_income": 6100.0,
                "hire_date": date(2021, 7, 1),
                "years_at_company": 4,
                "attrition": "Y",
                "overtime": "Y",
                "department_id": 3,
                "department_name": "Sales",
                "manager_id": None,
            },
            {
                "employee_id": 9003,
                "first_name": "[DEMO] Clara",
                "last_name": "Patel",
                "age": 38,
                "gender": "Female",
                "marital_status": "Married",
                "education": 4,
                "job_role": "Human Resources",
                "job_level": 2,
                "monthly_income": 5200.0,
                "hire_date": date(2022, 2, 10),
                "years_at_company": 3,
                "attrition": "N",
                "overtime": "N",
                "department_id": 1,
                "department_name": "Human Resources",
                "manager_id": None,
            },
            {
                "employee_id": 9004,
                "first_name": "[DEMO] David",
                "last_name": "Kim",
                "age": 41,
                "gender": "Male",
                "marital_status": "Divorced",
                "education": 5,
                "job_role": "Manager",
                "job_level": 4,
                "monthly_income": 15200.0,
                "hire_date": date(2019, 5, 20),
                "years_at_company": 6,
                "attrition": "N",
                "overtime": "Y",
                "department_id": 2,
                "department_name": "Research & Development",
                "manager_id": None,
            },
        ]

        self.scd_history: list[dict[str, Any]] = [
            {
                "employee_key": 1,
                "employee_id": 9001,
                "full_name": "[DEMO] Alice Carter",
                "version_number": 1,
                "department_id": 2,
                "department_name": "Research & Development",
                "job_role": "Laboratory Technician",
                "job_level": 2,
                "monthly_income": 6800.0,
                "attrition": None,
                "overtime": None,
                "start_date": date(2020, 3, 15),
                "end_date": date(2023, 6, 30),
                "is_current": 0,
                "snapshot_source_note": "[DEMO] Historical attrition & overtime unavailable in source (NULL)",
            },
            {
                "employee_key": 2,
                "employee_id": 9001,
                "full_name": "[DEMO] Alice Carter",
                "version_number": 2,
                "department_id": 2,
                "department_name": "Research & Development",
                "job_role": "Research Scientist",
                "job_level": 3,
                "monthly_income": 9400.0,
                "attrition": "N",
                "overtime": "N",
                "start_date": date(2023, 7, 1),
                "end_date": date(9999, 12, 31),
                "is_current": 1,
                "snapshot_source_note": "[DEMO] Current active snapshot",
            },
            {
                "employee_key": 3,
                "employee_id": 9002,
                "full_name": "[DEMO] Brian Nguyen",
                "version_number": 1,
                "department_id": 3,
                "department_name": "Sales",
                "job_role": "Sales Executive",
                "job_level": 2,
                "monthly_income": 6100.0,
                "attrition": "Y",
                "overtime": "Y",
                "start_date": date(2021, 7, 1),
                "end_date": date(9999, 12, 31),
                "is_current": 1,
                "snapshot_source_note": "[DEMO] Current active snapshot",
            },
            {
                "employee_key": 4,
                "employee_id": 9003,
                "full_name": "[DEMO] Clara Patel",
                "version_number": 1,
                "department_id": 1,
                "department_name": "Human Resources",
                "job_role": "Human Resources",
                "job_level": 2,
                "monthly_income": 5200.0,
                "attrition": "N",
                "overtime": "N",
                "start_date": date(2022, 2, 10),
                "end_date": date(9999, 12, 31),
                "is_current": 1,
                "snapshot_source_note": "[DEMO] Current active snapshot",
            },
            {
                "employee_key": 5,
                "employee_id": 9004,
                "full_name": "[DEMO] David Kim",
                "version_number": 1,
                "department_id": 2,
                "department_name": "Research & Development",
                "job_role": "Manager",
                "job_level": 4,
                "monthly_income": 15200.0,
                "attrition": "N",
                "overtime": "Y",
                "start_date": date(2019, 5, 20),
                "end_date": date(9999, 12, 31),
                "is_current": 1,
                "snapshot_source_note": "[DEMO] Current active snapshot",
            },
        ]

        self.projects: list[dict[str, Any]] = [
            {
                "project_id": 901,
                "project_name": "[DEMO] BioSensor Analytics",
                "department_id": 2,
                "department_name": "Research & Development",
                "start_date": date(2023, 1, 15),
                "end_date": None,
                "status": "Active",
                "budget": 250000.0,
            },
            {
                "project_id": 902,
                "project_name": "[DEMO] Enterprise CRM Pilot",
                "department_id": 3,
                "department_name": "Sales",
                "start_date": date(2024, 3, 1),
                "end_date": None,
                "status": "Active",
                "budget": 180000.0,
            },
            {
                "project_id": 903,
                "project_name": "[DEMO] HR Onboarding Revamp",
                "department_id": 1,
                "department_name": "Human Resources",
                "start_date": date(2022, 6, 1),
                "end_date": date(2024, 12, 31),
                "status": "Completed",
                "budget": 95000.0,
            },
        ]

        self.assignments: list[dict[str, Any]] = [
            {
                "assignment_id": 1,
                "employee_id": 9001,
                "project_id": 901,
                "role_on_project": "Project Contributor",
                "allocation_pct": 75.0,
                "assigned_date": date(2023, 2, 1),
                "end_date": None,
            },
            {
                "assignment_id": 2,
                "employee_id": 9004,
                "project_id": 901,
                "role_on_project": "Project Lead",
                "allocation_pct": 60.0,
                "assigned_date": date(2023, 1, 20),
                "end_date": None,
            },
            {
                "assignment_id": 3,
                "employee_id": 9002,
                "project_id": 902,
                "role_on_project": "Project Contributor",
                "allocation_pct": 80.0,
                "assigned_date": date(2024, 3, 15),
                "end_date": None,
            },
        ]

        self.reviews: list[dict[str, Any]] = [
            {
                "review_id": 1,
                "employee_id": 9001,
                "project_id": 901,
                "review_date": date(2024, 11, 15),
                "performance_rating": 5,
                "job_satisfaction": 4,
                "work_life_balance": 3,
                "environment_satisfaction": 4,
                "reviewer_comments": "[DEMO] Outstanding research delivery",
            },
            {
                "review_id": 2,
                "employee_id": 9002,
                "project_id": 902,
                "review_date": date(2024, 10, 20),
                "performance_rating": 3,
                "job_satisfaction": 2,
                "work_life_balance": 2,
                "environment_satisfaction": 3,
                "reviewer_comments": "[DEMO] Solid quota attainment",
            },
            {
                "review_id": 3,
                "employee_id": 9003,
                "project_id": None,
                "review_date": date(2025, 4, 10),
                "performance_rating": 4,
                "job_satisfaction": 4,
                "work_life_balance": 4,
                "environment_satisfaction": 3,
                "reviewer_comments": "[DEMO] Strong HR operations support",
            },
            {
                "review_id": 4,
                "employee_id": 9004,
                "project_id": 901,
                "review_date": date(2025, 8, 5),
                "performance_rating": 4,
                "job_satisfaction": 3,
                "work_life_balance": 3,
                "environment_satisfaction": 4,
                "reviewer_comments": "[DEMO] Effective team leadership",
            },
        ]


class MockEmployeeManager:
    """In-memory demonstration counterpart of EmployeeManager."""

    def __init__(
        self,
        store: _DemoStore | None = None,
        current_user: AuthenticatedUser | None = None,
    ) -> None:
        self._store = store or _DemoStore()
        self.current_user = current_user

    def set_current_user(self, current_user: AuthenticatedUser | None) -> None:
        self.current_user = current_user

    @requires_permission("employees.write")
    def add_employee(self, emp: Employee, sync_dwh: bool = True) -> int:
        emp.validate()
        if emp.employee_id is not None and any(
            e["employee_id"] == int(emp.employee_id) for e in self._store.employees
        ):
            raise ValueError(f"Employee ID {emp.employee_id} already exists.")
        if int(emp.department_id) not in self._store._dept_map:
            raise ValueError(f"Unknown department_id {emp.department_id}.")
        new_id = emp.employee_id or (max((e["employee_id"] for e in self._store.employees), default=9000) + 1)
        dept_name = self._store._dept_map.get(int(emp.department_id), "Unknown")
        rec = {
            **emp.to_dict(),
            "employee_id": new_id,
            "department_name": dept_name,
        }
        self._store.employees.append(rec)
        if sync_dwh:
            next_key = max((h["employee_key"] for h in self._store.scd_history), default=0) + 1
            self._store.scd_history.append(
                {
                    "employee_key": next_key,
                    "employee_id": new_id,
                    "full_name": emp.full_name,
                    "version_number": 1,
                    "department_id": int(emp.department_id),
                    "department_name": dept_name,
                    "job_role": emp.job_role,
                    "job_level": int(emp.job_level),
                    "monthly_income": float(emp.monthly_income),
                    "attrition": emp.attrition,
                    "overtime": emp.overtime,
                    "start_date": emp.hire_date,
                    "end_date": date(9999, 12, 31),
                    "is_current": 1,
                    "snapshot_source_note": "[DEMO] Current active snapshot",
                }
            )
        return new_id

    @requires_permission("employees.profile.read")
    def get_employee(self, employee_id: int) -> dict[str, Any] | None:
        for e in self._store.employees:
            if e["employee_id"] == int(employee_id):
                return dict(e)
        return None

    @requires_permission("projects.write")
    def get_employee_assignment_profile(self, employee_id: int) -> dict[str, Any] | None:
        employee = next(
            (item for item in self._store.employees if item["employee_id"] == int(employee_id)),
            None,
        )
        if employee is None:
            return None
        return {
            key: employee[key]
            for key in (
                "employee_id",
                "first_name",
                "last_name",
                "job_role",
                "hire_date",
                "department_id",
                "department_name",
            )
        }

    @requires_permission("reviews.submit")
    def get_employee_review_profile(self, employee_id: int) -> dict[str, Any] | None:
        employee = next(
            (item for item in self._store.employees if item["employee_id"] == int(employee_id)),
            None,
        )
        if employee is None:
            return None
        return {
            key: employee[key]
            for key in (
                "employee_id",
                "first_name",
                "last_name",
                "hire_date",
                "department_id",
                "department_name",
            )
        }

    @requires_permission("employees.directory.read")
    def list_employees(
        self,
        department_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
        search: str | None = None,
    ) -> pd.DataFrame:
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative.")
        rows = self._store.employees
        if department_id is not None:
            rows = [e for e in rows if e["department_id"] == int(department_id)]
        search_term = str(search).strip() if search is not None else ""
        if search_term:
            if search_term.isdigit():
                rows = [e for e in rows if e["employee_id"] == int(search_term)]
            else:
                needle = search_term.lower()
                rows = [
                    e
                    for e in rows
                    if needle in e["first_name"].lower()
                    or needle in e["last_name"].lower()
                    or needle in f"{e['first_name']} {e['last_name']}".lower()
                ]
        rows = sorted(rows, key=lambda e: e["employee_id"])
        sliced = rows[offset : offset + limit]
        cols = [
            "employee_id",
            "first_name",
            "last_name",
            "department_id",
            "department_name",
            "job_role",
            "job_level",
            "monthly_income",
            "hire_date",
            "attrition",
            "overtime",
        ]
        if not sliced:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(sliced)[cols]

    @requires_permission("employees.write")
    def update_employee(self, employee_id: int, sync_dwh: bool = True, **fields: Any) -> bool:
        emp = next((e for e in self._store.employees if e["employee_id"] == int(employee_id)), None)
        if emp is None or not fields:
            return False
        updates = {k: v for k, v in fields.items() if k in emp and emp.get(k) != v}
        if not updates:
            return False
        if "monthly_income" in updates and float(updates["monthly_income"]) <= 0:
            raise ValueError("monthly_income must be positive.")
        if "job_level" in updates and not (1 <= int(updates["job_level"]) <= 5):
            raise ValueError("job_level must be between 1 and 5.")
        if "attrition" in updates and str(updates["attrition"]).upper() not in {"Y", "N"}:
            raise ValueError("attrition must be 'Y' or 'N'.")
        if "overtime" in updates and str(updates["overtime"]).upper() not in {"Y", "N"}:
            raise ValueError("overtime must be 'Y' or 'N'.")
        for k, v in updates.items():
            emp[k] = v
        if "department_id" in updates:
            emp["department_name"] = self._store._dept_map.get(int(emp["department_id"]), "Unknown")
        if sync_dwh:
            for h in self._store.scd_history:
                if h["employee_id"] == int(employee_id) and h["is_current"] == 1:
                    h["full_name"] = f"{emp['first_name']} {emp['last_name']}"
                    h["department_id"] = emp["department_id"]
                    h["department_name"] = emp["department_name"]
                    h["job_role"] = emp["job_role"]
                    h["job_level"] = emp["job_level"]
                    h["monthly_income"] = emp["monthly_income"]
                    h["attrition"] = emp["attrition"]
                    h["overtime"] = emp["overtime"]
        return True

    @requires_permission("employees.write")
    def update_employee_department(
        self,
        employee_id: int,
        new_department_id: int,
        new_job_role: str | None = None,
        new_salary: float | None = None,
        new_job_level: int | None = None,
        effective_date: date | str | None = None,
        return_details: bool = False,
    ) -> bool | DepartmentChangeResult:
        if int(new_department_id) <= 0:
            raise ValueError("new_department_id must be a positive integer.")
        if new_salary is not None and float(new_salary) <= 0:
            raise ValueError("new_salary must be positive.")
        if new_job_level is not None and not (1 <= int(new_job_level) <= 5):
            raise ValueError("new_job_level must be between 1 and 5.")
        emp = next((e for e in self._store.employees if e["employee_id"] == int(employee_id)), None)
        if emp is None:
            return DepartmentChangeResult(False, False, False) if return_details else False
        eff = (
            date.fromisoformat(effective_date)
            if isinstance(effective_date, str)
            else (effective_date or date.today())
        )
        target_dept = int(new_department_id)
        if target_dept not in self._store._dept_map:
            raise ValueError(f"Unknown department_id {target_dept}.")
        target_role = new_job_role.strip() if new_job_role is not None else emp["job_role"]
        target_level = int(new_job_level) if new_job_level is not None else int(emp["job_level"])
        target_salary = float(new_salary) if new_salary is not None else float(emp["monthly_income"])

        if (
            int(emp["department_id"]) == target_dept
            and emp["job_role"] == target_role
            and int(emp["job_level"]) == target_level
            and float(emp["monthly_income"]) == target_salary
        ):
            return DepartmentChangeResult(False, False, False) if return_details else False

        emp["department_id"] = target_dept
        emp["department_name"] = self._store._dept_map.get(target_dept, "Unknown")
        emp["job_role"] = target_role
        emp["monthly_income"] = target_salary
        emp["job_level"] = target_level

        versions = [h for h in self._store.scd_history if h["employee_id"] == int(employee_id)]
        for h in versions:
            if h["is_current"] == 1:
                h["is_current"] = 0
                h["attrition"] = None
                h["overtime"] = None
                h["end_date"] = max(h["start_date"], eff - timedelta(days=1))
                h["snapshot_source_note"] = "[DEMO] Historical attrition & overtime unavailable in source (NULL)"
        next_key = max((h["employee_key"] for h in self._store.scd_history), default=0) + 1
        self._store.scd_history.append(
            {
                "employee_key": next_key,
                "employee_id": int(employee_id),
                "full_name": f"{emp['first_name']} {emp['last_name']}",
                "version_number": len(versions) + 1,
                "department_id": emp["department_id"],
                "department_name": emp["department_name"],
                "job_role": emp["job_role"],
                "job_level": emp["job_level"],
                "monthly_income": emp["monthly_income"],
                "attrition": emp["attrition"],
                "overtime": emp["overtime"],
                "start_date": eff,
                "end_date": date(9999, 12, 31),
                "is_current": 1,
                "snapshot_source_note": "[DEMO] Current active snapshot",
            }
        )
        return DepartmentChangeResult(True, True, True) if return_details else True

    @requires_permission("employees.write")
    def delete_employee(self, employee_id: int) -> bool:
        before = len(self._store.employees)
        self._store.employees = [e for e in self._store.employees if e["employee_id"] != int(employee_id)]
        return len(self._store.employees) < before

    @requires_any_permission("employees.directory.read", "analytics.full")
    def list_departments(self) -> list[dict[str, Any]]:
        return [dict(d) for d in self._store.departments]

    @requires_any_permission("employees.scd.read", "analytics.scd")
    def get_employee_scd_history(self, employee_id: int) -> pd.DataFrame:
        rows = [dict(h) for h in self._store.scd_history if h["employee_id"] == int(employee_id)]
        rows.sort(key=lambda r: (r["start_date"], r["employee_key"]))
        if not rows:
            return pd.DataFrame(
                columns=[
                    "employee_key",
                    "employee_id",
                    "full_name",
                    "version_number",
                    "department_id",
                    "department_name",
                    "job_role",
                    "job_level",
                    "monthly_income",
                    "attrition",
                    "overtime",
                    "start_date",
                    "end_date",
                    "is_current",
                    "snapshot_source_note",
                ]
            )
        return pd.DataFrame(rows)


class MockProjectManager:
    """In-memory demonstration counterpart of ProjectManager."""

    def __init__(
        self,
        store: _DemoStore | None = None,
        current_user: AuthenticatedUser | None = None,
    ) -> None:
        self._store = store or _DemoStore()
        self.current_user = current_user

    def set_current_user(self, current_user: AuthenticatedUser | None) -> None:
        self.current_user = current_user

    @requires_permission("projects.write")
    def create_project(self, p: Project) -> int:
        p.validate()
        new_id = p.project_id or (max((x["project_id"] for x in self._store.projects), default=900) + 1)
        self._store.projects.append(
            {
                **p.to_dict(),
                "project_id": new_id,
                "department_name": self._store._dept_map.get(int(p.department_id), "Unknown"),
            }
        )
        return new_id

    @requires_permission("projects.read")
    def get_project(self, project_id: int) -> dict[str, Any] | None:
        for p in self._store.projects:
            if p["project_id"] == int(project_id):
                return dict(p)
        return None

    @requires_permission("projects.read")
    def list_projects(
        self,
        department_id: int | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
        search: str | None = None,
    ) -> pd.DataFrame:
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative.")
        rows = self._store.projects
        if department_id is not None:
            rows = [p for p in rows if p["department_id"] == int(department_id)]
        if status is not None:
            rows = [p for p in rows if p["status"] == status]
        search_term = str(search).strip() if search is not None else ""
        if search_term:
            needle = search_term.lower()
            rows = [
                p
                for p in rows
                if needle in p["project_name"].lower()
                or (search_term.isdigit() and p["project_id"] == int(search_term))
            ]
        rows = sorted(rows, key=lambda p: p["project_id"])
        enriched = []
        for p in rows[offset : offset + limit]:
            assigned = len({a["employee_id"] for a in self._store.assignments if a["project_id"] == p["project_id"]})
            enriched.append({**p, "assigned_count": assigned})
        cols = [
            "project_id",
            "project_name",
            "department_id",
            "department_name",
            "start_date",
            "end_date",
            "status",
            "budget",
            "assigned_count",
        ]
        if not enriched:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(enriched)[cols]

    @requires_permission("projects.write")
    def update_project(self, project_id: int, **fields: Any) -> bool:
        proj = next((p for p in self._store.projects if p["project_id"] == int(project_id)), None)
        if proj is None or not fields:
            return False
        allowed = {"project_name", "department_id", "start_date", "end_date", "status", "budget"}
        unknown = set(fields.keys()) - allowed
        if unknown:
            raise ValueError(f"Unsupported project update field(s): {sorted(unknown)}")
        merged = {
            "project_name": fields.get("project_name", proj["project_name"]),
            "department_id": fields.get("department_id", proj["department_id"]),
            "start_date": fields.get("start_date", proj["start_date"]),
            "end_date": fields.get("end_date", proj["end_date"]),
            "status": fields.get("status", proj["status"]),
            "budget": fields.get("budget", proj["budget"]),
        }
        Project(project_id=int(project_id), **merged).validate()
        for k, v in fields.items():
            if k in proj:
                proj[k] = v
        if "department_id" in fields:
            proj["department_name"] = self._store._dept_map.get(int(proj["department_id"]), "Unknown")
        return True

    @requires_permission("projects.write")
    def assign_employee(
        self,
        employee_id: int,
        project_id: int,
        role: str,
        allocation_pct: float,
        assigned_date: date | str | None = None,
        end_date: date | str | None = None,
    ) -> int:
        start, end = validate_assignment_inputs(
            employee_id=employee_id,
            project_id=project_id,
            role=role,
            allocation_pct=allocation_pct,
            assigned_date=assigned_date,
            end_date=end_date,
        )
        emp = next((e for e in self._store.employees if e["employee_id"] == int(employee_id)), None)
        proj = next((p for p in self._store.projects if p["project_id"] == int(project_id)), None)
        existing = [
            a
            for a in self._store.assignments
            if a["employee_id"] == int(employee_id) and a["project_id"] == int(project_id)
        ]
        validate_assignment_rules(
            employee=emp,
            project=proj,
            assigned_date=start,
            end_date=end,
            existing_assignments=existing,
        )
        new_id = max((a["assignment_id"] for a in self._store.assignments), default=0) + 1
        self._store.assignments.append(
            {
                "assignment_id": new_id,
                "employee_id": int(employee_id),
                "project_id": int(project_id),
                "role_on_project": str(role).strip(),
                "allocation_pct": float(allocation_pct),
                "assigned_date": start,
                "end_date": end,
            }
        )
        return new_id

    @requires_permission("projects.read")
    def get_project_assignments(
        self,
        project_id: int | None = None,
        limit: int = 200,
        employee_id: int | None = None,
    ) -> pd.DataFrame:
        if limit <= 0:
            raise ValueError("limit must be positive.")
        emp_map = {e["employee_id"]: e for e in self._store.employees}
        proj_map = {p["project_id"]: p for p in self._store.projects}
        rows = []
        for a in self._store.assignments:
            if project_id is not None and a["project_id"] != int(project_id):
                continue
            if employee_id is not None and a["employee_id"] != int(employee_id):
                continue
            e = emp_map.get(a["employee_id"], {})
            p = proj_map.get(a["project_id"], {})
            rows.append(
                {
                    "assignment_id": a["assignment_id"],
                    "project_id": a["project_id"],
                    "project_name": p.get("project_name", ""),
                    "project_status": p.get("status", ""),
                    "employee_id": a["employee_id"],
                    "full_name": f"{e.get('first_name', '')} {e.get('last_name', '')}".strip(),
                    "job_role": e.get("job_role", ""),
                    "role_on_project": a["role_on_project"],
                    "allocation_pct": a["allocation_pct"],
                    "assigned_date": a["assigned_date"],
                    "end_date": a["end_date"],
                }
            )
        rows.sort(key=lambda r: (-float(r["allocation_pct"]), int(r["assignment_id"])))
        cols = [
            "assignment_id",
            "project_id",
            "project_name",
            "project_status",
            "employee_id",
            "full_name",
            "job_role",
            "role_on_project",
            "allocation_pct",
            "assigned_date",
            "end_date",
        ]
        if not rows:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(rows[:limit])[cols]


class MockReviewManager:
    """In-memory demonstration counterpart of ReviewManager."""

    def __init__(
        self,
        store: _DemoStore | None = None,
        current_user: AuthenticatedUser | None = None,
    ) -> None:
        self._store = store or _DemoStore()
        self.current_user = current_user

    def set_current_user(self, current_user: AuthenticatedUser | None) -> None:
        self.current_user = current_user

    @requires_permission("reviews.submit")
    def submit_review(self, r: Review) -> int:
        r.validate()
        emp = next((e for e in self._store.employees if e["employee_id"] == int(r.employee_id)), None)
        validate_review_dates(emp, r.review_date)
        if r.project_id is not None and not any(
            p["project_id"] == int(r.project_id) for p in self._store.projects
        ):
            raise ValueError(f"Cannot associate review with nonexistent project_id={r.project_id}.")
        new_id = max((x["review_id"] for x in self._store.reviews), default=0) + 1
        self._store.reviews.append({**r.to_dict(), "review_id": new_id})
        return new_id

    @requires_permission("reviews.read")
    def get_review(self, review_id: int) -> dict[str, Any] | None:
        emp_map = {e["employee_id"]: f"{e['first_name']} {e['last_name']}" for e in self._store.employees}
        proj_map = {p["project_id"]: p["project_name"] for p in self._store.projects}
        for r in self._store.reviews:
            if r["review_id"] == int(review_id):
                return {
                    **r,
                    "employee_name": emp_map.get(r["employee_id"], "[DEMO] Unknown"),
                    "project_name": proj_map.get(r["project_id"]) if r["project_id"] is not None else None,
                }
        return None

    @requires_permission("reviews.read")
    def list_reviews(
        self,
        employee_id: int | None = None,
        project_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
    ) -> pd.DataFrame:
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative.")
        parsed_start = coerce_date(start_date, "start_date") if start_date is not None else None
        parsed_end = coerce_date(end_date, "end_date") if end_date is not None else None
        if parsed_start is not None and parsed_end is not None and parsed_end < parsed_start:
            raise ValueError("end_date cannot be earlier than start_date.")

        rows = self._store.reviews
        if employee_id is not None:
            rows = [r for r in rows if r["employee_id"] == int(employee_id)]
        if project_id is not None:
            rows = [r for r in rows if r["project_id"] == int(project_id)]
        if parsed_start is not None:
            rows = [r for r in rows if r["review_date"] >= parsed_start]
        if parsed_end is not None:
            rows = [r for r in rows if r["review_date"] <= parsed_end]
        rows = sorted(rows, key=lambda r: (r["review_date"], r["review_id"]), reverse=True)
        emp_map = {e["employee_id"]: f"{e['first_name']} {e['last_name']}" for e in self._store.employees}
        proj_map = {p["project_id"]: p["project_name"] for p in self._store.projects}
        enriched = [
            {
                **r,
                "employee_name": emp_map.get(r["employee_id"], "[DEMO] Unknown"),
                "project_name": proj_map.get(r["project_id"]) if r["project_id"] is not None else None,
            }
            for r in rows[offset : offset + limit]
        ]
        cols = [
            "review_id",
            "employee_id",
            "employee_name",
            "project_id",
            "project_name",
            "review_date",
            "performance_rating",
            "job_satisfaction",
            "work_life_balance",
            "environment_satisfaction",
            "reviewer_comments",
        ]
        if not enriched:
            return pd.DataFrame(columns=cols)
        return pd.DataFrame(enriched)[cols]

    @requires_permission("reviews.write")
    def update_review(self, review_id: int, **fields: Any) -> bool:
        rev = next((r for r in self._store.reviews if r["review_id"] == int(review_id)), None)
        if rev is None or not fields:
            return False
        allowed = {
            "project_id",
            "review_date",
            "performance_rating",
            "job_satisfaction",
            "work_life_balance",
            "environment_satisfaction",
            "reviewer_comments",
        }
        unknown = set(fields.keys()) - allowed
        if unknown:
            raise ValueError(f"Unsupported review update field(s): {sorted(unknown)}")
        merged = {**rev, **fields}
        validated = Review(**merged)
        emp = next((e for e in self._store.employees if e["employee_id"] == int(rev["employee_id"])), None)
        validate_review_dates(emp, validated.review_date)
        if validated.project_id is not None and not any(
            p["project_id"] == int(validated.project_id) for p in self._store.projects
        ):
            raise ValueError(
                f"Cannot associate review with nonexistent project_id={validated.project_id}."
            )
        rev.update(fields)
        if "review_date" in fields:
            rev["review_date"] = validated.review_date
        return True


class MockAnalyticsManager:
    """In-memory demonstration counterpart of AnalyticsManager."""

    def __init__(
        self,
        store: _DemoStore | None = None,
        current_user: AuthenticatedUser | None = None,
    ) -> None:
        self._store = store or _DemoStore()
        self.current_user = current_user

    def set_current_user(self, current_user: AuthenticatedUser | None) -> None:
        self.current_user = current_user

    @requires_permission("analytics.kpi")
    def kpi_summary(self) -> dict[str, Any]:
        total_emp = len(self._store.employees)
        attr_cnt = sum(1 for e in self._store.employees if e["attrition"] == "Y")
        total_rev = len(self._store.reviews)
        avg_rating = (
            round(sum(r["performance_rating"] for r in self._store.reviews) / total_rev, 4)
            if total_rev
            else 0.0
        )
        active_proj = sum(1 for p in self._store.projects if p["status"] == "Active")
        return {
            "total_employees": total_emp,
            "total_reviews": total_rev,
            "avg_rating": avg_rating,
            "attrition_count": attr_cnt,
            "attrition_rate": round(100.0 * attr_cnt / total_emp, 2) if total_emp else 0.0,
            "active_projects": active_proj,
        }

    @requires_permission("analytics.full")
    def yoy_performance_trend(self, department: str | None = None) -> pd.DataFrame:
        emp_dept = {e["employee_id"]: e["department_name"] for e in self._store.employees}
        rows = []
        for r in self._store.reviews:
            dname = emp_dept.get(r["employee_id"], "Unknown")
            if department and dname != department:
                continue
            rows.append(
                {
                    "year": r["review_date"].year,
                    "department_name": dname,
                    "performance_rating": r["performance_rating"],
                }
            )
        cols = ["year", "department_name", "review_count", "avg_rating", "prev_year_avg_rating", "yoy_rating_delta"]
        if not rows:
            return pd.DataFrame(columns=cols)
        df = (
            pd.DataFrame(rows)
            .groupby(["year", "department_name"], as_index=False)
            .agg(review_count=("performance_rating", "count"), avg_rating=("performance_rating", "mean"))
            .sort_values(["department_name", "year"])
        )
        df["avg_rating"] = df["avg_rating"].round(4)
        df["prev_year_avg_rating"] = df.groupby("department_name")["avg_rating"].shift(1)
        df["yoy_rating_delta"] = (df["avg_rating"] - df["prev_year_avg_rating"]).round(4)
        return df.sort_values(["year", "department_name"]).reset_index(drop=True)

    @requires_permission("analytics.full")
    def top_performers_by_department(
        self,
        top_n: int = 3,
        department: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> pd.DataFrame:
        if int(top_n) <= 0:
            raise ValueError("top_n must be a positive integer.")
        if limit is not None and int(limit) <= 0:
            raise ValueError("limit must be a positive integer.")
        if int(offset) < 0:
            raise ValueError("offset must be non-negative.")
        emp_map = {e["employee_id"]: e for e in self._store.employees}
        rows = [
            {
                "department_name": emp_map[r["employee_id"]]["department_name"],
                "employee_id": r["employee_id"],
                "full_name": f"{emp_map[r['employee_id']]['first_name']} {emp_map[r['employee_id']]['last_name']}",
                "performance_rating": r["performance_rating"],
            }
            for r in self._store.reviews
            if r["employee_id"] in emp_map
        ]
        cols = ["department_name", "employee_id", "full_name", "review_count", "avg_rating", "rank_in_dept"]
        if not rows:
            return pd.DataFrame(columns=cols)
        df = (
            pd.DataFrame(rows)
            .groupby(["department_name", "employee_id", "full_name"], as_index=False)
            .agg(review_count=("performance_rating", "count"), avg_rating=("performance_rating", "mean"))
        )
        df["avg_rating"] = df["avg_rating"].round(4)
        df["rank_in_dept"] = df.groupby("department_name")["avg_rating"].rank(method="dense", ascending=False).astype(int)
        df = df[df["rank_in_dept"] <= int(top_n)]
        if department is not None and str(department).strip():
            df = df[df["department_name"] == str(department).strip()]
        df = df.sort_values(
            ["department_name", "rank_in_dept", "review_count", "full_name", "employee_id"],
            ascending=[True, True, False, True, True],
        ).reset_index(drop=True)
        if limit is not None:
            return df.iloc[int(offset) : int(offset) + int(limit)].reset_index(drop=True)
        return df

    @requires_permission("analytics.full")
    def top_performers_summary(
        self,
        top_n: int = 3,
        department: str | None = None,
    ) -> dict[str, Any]:
        full = self.top_performers_by_department(top_n=top_n, department=department)
        if full.empty:
            return {"total_rows": 0, "rank_counts": {}}
        vc = full["rank_in_dept"].value_counts().sort_index()
        rank_counts = {int(k): int(v) for k, v in vc.items()}
        return {"total_rows": sum(rank_counts.values()), "rank_counts": rank_counts}

    @requires_permission("analytics.full")
    def attrition_risk_by_department(self) -> pd.DataFrame:
        cols = [
            "department_name",
            "headcount",
            "attrition_count",
            "attrition_rate",
            "overtime_count",
            "overtime_pct",
            "avg_satisfaction",
            "avg_work_life_balance",
            "avg_environment_satisfaction",
        ]
        if not self._store.employees:
            return pd.DataFrame(columns=cols)
        emp_df = pd.DataFrame(self._store.employees)
        emp_agg = emp_df.groupby("department_name", as_index=False).agg(
            headcount=("employee_id", "count"),
            attrition_count=("attrition", lambda s: int((s == "Y").sum())),
            overtime_count=("overtime", lambda s: int((s == "Y").sum())),
        )
        emp_agg["attrition_rate"] = (100.0 * emp_agg["attrition_count"] / emp_agg["headcount"]).round(2)
        emp_agg["overtime_pct"] = (100.0 * emp_agg["overtime_count"] / emp_agg["headcount"]).round(2)
        if not self._store.reviews:
            for col in ("avg_satisfaction", "avg_work_life_balance", "avg_environment_satisfaction"):
                emp_agg[col] = None
            return emp_agg.sort_values(["attrition_rate", "department_name"], ascending=[False, True]).reset_index(drop=True)[cols]

        rev_df = pd.DataFrame(self._store.reviews).merge(
            emp_df[["employee_id", "department_name"]], on="employee_id", how="left"
        )
        sat_agg = rev_df.groupby("department_name", as_index=False).agg(
            avg_satisfaction=("job_satisfaction", "mean"),
            avg_work_life_balance=("work_life_balance", "mean"),
            avg_environment_satisfaction=("environment_satisfaction", "mean"),
        )
        merged = emp_agg.merge(sat_agg, on="department_name", how="left").sort_values(
            ["attrition_rate", "department_name"], ascending=[False, True]
        )
        return merged.reset_index(drop=True)[cols]

    @requires_permission("analytics.project")
    def project_bottlenecks(self) -> pd.DataFrame:
        cols = [
            "project_id",
            "project_name",
            "status",
            "assigned_count",
            "avg_allocation_pct",
            "review_count",
            "avg_rating",
            "review_coverage_pct",
            "workload_rank",
            "bottleneck_indicator",
        ]
        if not self._store.projects:
            return pd.DataFrame(columns=cols)
        rows = []
        for idx, p in enumerate(self._store.projects, start=1):
            assigns = [a for a in self._store.assignments if a["project_id"] == p["project_id"]]
            revs = [r for r in self._store.reviews if r["project_id"] == p["project_id"]]
            assigned_cnt = len({a["employee_id"] for a in assigns})
            avg_alloc = round(sum(a["allocation_pct"] for a in assigns) / len(assigns), 2) if assigns else None
            rev_cnt = len(revs)
            avg_rat = round(sum(r["performance_rating"] for r in revs) / rev_cnt, 4) if rev_cnt else None
            cov = round(100.0 * rev_cnt / assigned_cnt, 2) if assigned_cnt else None
            if assigned_cnt == 0:
                indicator = "[DEMO] Unstaffed"
            elif rev_cnt == 0:
                indicator = "[DEMO] Unreviewed Staffed Project"
            elif (avg_alloc or 0) >= 64:
                indicator = "[DEMO] High Avg Allocation"
            elif (cov or 0) < 75.0:
                indicator = "[DEMO] Low Review Coverage"
            else:
                indicator = "[DEMO] Normal"
            rows.append(
                {
                    "project_id": p["project_id"],
                    "project_name": p["project_name"],
                    "status": p["status"],
                    "assigned_count": assigned_cnt,
                    "avg_allocation_pct": avg_alloc,
                    "review_count": rev_cnt,
                    "avg_rating": avg_rat,
                    "review_coverage_pct": cov,
                    "workload_rank": idx,
                    "bottleneck_indicator": indicator,
                }
            )
        return pd.DataFrame(rows)[cols]

    @requires_permission("analytics.scd")
    def employee_scd_history(self, employee_id: int) -> pd.DataFrame:
        return MockEmployeeManager(self._store, self.current_user).get_employee_scd_history(employee_id)


class MockAuthManager:
    """In-memory authentication and user administration for explicitly labeled demo accounts."""

    def __init__(
        self,
        store: _DemoStore | None = None,
        current_user: AuthenticatedUser | None = None,
    ) -> None:
        self._store = store or _DemoStore()
        self.current_user = current_user

    def set_current_user(self, current_user: AuthenticatedUser | None) -> None:
        self.current_user = current_user

    def check_schema(self) -> None:
        return None

    def has_users(self) -> bool:
        return any(bool(user["is_active"]) for user in self._store.auth_users)

    def get_authenticated_user(self, user_id: int) -> AuthenticatedUser | None:
        account = next(
            (
                user
                for user in self._store.auth_users
                if user["user_id"] == int(user_id) and user["is_active"]
            ),
            None,
        )
        if account is None:
            return None
        return AuthenticatedUser(
            user_id=int(account["user_id"]),
            username=str(account["username"]),
            role=str(account["role_name"]),
            employee_id=account["employee_id"],
            is_demo=bool(account["is_demo"]),
        )

    def available_demo_roles(self) -> list[dict[str, str]]:
        return [
            {"role": str(user["role_name"]), "username": str(user["username"])}
            for user in self._store.auth_users
            if bool(user["is_active"]) and bool(user["is_demo"])
        ]

    def login_as_role(self, role: str) -> AuthenticatedUser:
        role_name = str(role).strip().lower()
        account = next(
            (
                user
                for user in self._store.auth_users
                if user["role_name"] == role_name and user["is_active"] and user["is_demo"]
            ),
            None,
        )
        if account is None:
            raise AuthenticationError("That demo role is not available.")
        return AuthenticatedUser(
            user_id=int(account["user_id"]),
            username=str(account["username"]),
            role=str(account["role_name"]),
            employee_id=account["employee_id"],
            is_demo=True,
        )

    def authenticate(self, username: str, password: str) -> AuthenticatedUser:
        normalized = str(username).strip().lower()
        account = next(
            (user for user in self._store.auth_users if user["username"].lower() == normalized),
            None,
        )
        if (
            account is None
            or not account["is_active"]
            or not account["password_hash"]
            or not verify_password(password, str(account["password_hash"]))
        ):
            raise AuthenticationError("Invalid username or password.")
        return AuthenticatedUser(
            user_id=int(account["user_id"]),
            username=str(account["username"]),
            role=str(account["role_name"]),
            employee_id=account["employee_id"],
            is_demo=True,
        )

    @requires_permission("users.manage")
    def list_users(self) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in user.items() if key != "password_hash"}
            for user in sorted(self._store.auth_users, key=lambda item: item["username"].lower())
        ]

    @requires_permission("users.manage")
    def create_user(
        self,
        username: str,
        password: str,
        role: str,
        employee_id: int | None = None,
    ) -> int:
        normalized = str(username).strip().lower()
        if not normalized or any(user["username"].lower() == normalized for user in self._store.auth_users):
            raise ValueError("Username is empty or already exists.")
        role_name = str(role).strip().lower()
        if role_name not in {"admin", "hr", "project_manager", "analyst"}:
            raise ValueError(f"Unknown role {role!r}.")
        user_id = max(int(user["user_id"]) for user in self._store.auth_users) + 1
        self._store.auth_users.append(
            {
                "user_id": user_id,
                "username": normalized,
                "role_name": role_name,
                "employee_id": employee_id,
                "is_active": True,
                "created_at": "Demo session",
                "last_login_at": None,
                "password_hash": hash_password(password),
                "is_demo": False,
            }
        )
        return user_id

    @requires_permission("users.manage")
    def change_role(self, user_id: int, role: str) -> bool:
        target = next((user for user in self._store.auth_users if user["user_id"] == int(user_id)), None)
        role_name = str(role).strip().lower()
        if target is None:
            return False
        if role_name not in {"admin", "hr", "project_manager", "analyst"}:
            raise ValueError(f"Unknown role {role!r}.")
        if (
            self.current_user is not None
            and int(user_id) == self.current_user.user_id
            and role_name != "admin"
        ):
            raise ValueError("You cannot change your own Admin role.")
        if target["role_name"] == "admin" and role_name != "admin":
            other_admin = any(
                user["is_active"] and user["role_name"] == "admin" and user["user_id"] != int(user_id)
                for user in self._store.auth_users
            )
            if not other_admin:
                raise ValueError("At least one active Admin account must remain.")
        target["role_name"] = role_name
        return True

    @requires_permission("users.manage")
    def set_active(self, user_id: int, is_active: bool) -> bool:
        target_id = int(user_id)
        if self.current_user is not None and target_id == self.current_user.user_id and not is_active:
            raise ValueError("You cannot deactivate your own account.")
        target = next((user for user in self._store.auth_users if user["user_id"] == target_id), None)
        if target is None:
            return False
        if target["role_name"] == "admin" and not is_active:
            other_admin = any(
                user["is_active"] and user["role_name"] == "admin" and user["user_id"] != target_id
                for user in self._store.auth_users
            )
            if not other_admin:
                raise ValueError("At least one active Admin account must remain.")
        target["is_active"] = bool(is_active)
        return True

    @requires_permission("users.manage")
    def reset_password(self, user_id: int, password: str) -> bool:
        target = next((user for user in self._store.auth_users if user["user_id"] == int(user_id)), None)
        if target is None:
            return False
        target["password_hash"] = hash_password(password)
        return True
