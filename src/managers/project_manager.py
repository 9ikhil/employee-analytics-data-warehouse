"""OLTP Project & Assignment manager."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pandas as pd

from src.entities._helpers import (
    validate_assignment_inputs,
    validate_assignment_rules,
)
from src.entities.project import VALID_PROJECT_STATUSES, Project
from src.managers.base_manager import BaseManager
from src.permissions import requires_permission

logger = logging.getLogger(__name__)

_UPDATABLE_PROJECT_FIELDS: frozenset[str] = frozenset(
    {"project_name", "department_id", "start_date", "end_date", "status", "budget"}
)


class ProjectManager(BaseManager):
    """Data access manager for employee_oltp.Projects and Assignments."""

    @requires_permission("projects.write")
    def create_project(self, p: Project) -> int:
        """Validate and insert a new project into OLTP, returning project_id."""
        p.validate()
        params = (p.project_name, int(p.department_id), p.start_date, p.end_date, p.status, float(p.budget))
        if p.project_id is not None:
            sql = """
            INSERT INTO Projects (
                project_id, project_name, department_id, start_date, end_date, status, budget
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            """
            new_id = self.execute_write(sql, (int(p.project_id), *params), schema="oltp")
            return int(p.project_id) if new_id == 0 else new_id

        sql = """
        INSERT INTO Projects (
            project_name, department_id, start_date, end_date, status, budget
        ) VALUES (%s, %s, %s, %s, %s, %s)
        """
        return self.execute_write(sql, params, schema="oltp")

    @requires_permission("projects.read")
    def get_project(self, project_id: int) -> dict[str, Any] | None:
        """Fetch a single project by ID joined with department_name."""
        sql = """
        SELECT
            p.project_id, p.project_name, p.department_id, d.department_name,
            p.start_date, p.end_date, p.status, p.budget
        FROM Projects p
        INNER JOIN Departments d ON d.department_id = p.department_id
        WHERE p.project_id = %s
        """
        return self.fetch_one(sql, (int(project_id),), schema="oltp")

    @requires_permission("projects.read")
    def list_projects(
        self,
        department_id: int | None = None,
        status: str | None = None,
        limit: int = 100,
        offset: int = 0,
        search: str | None = None,
    ) -> pd.DataFrame:
        """List OLTP projects with optional department, status, search filters, and assignment counts."""
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative.")

        cols = (
            "project_id",
            "project_name",
            "department_id",
            "department_name",
            "start_date",
            "end_date",
            "status",
            "budget",
            "assigned_count",
        )
        sql = """
        SELECT
            p.project_id, p.project_name, p.department_id, d.department_name,
            p.start_date, p.end_date, p.status, p.budget,
            COUNT(DISTINCT a.employee_id) AS assigned_count
        FROM Projects p
        INNER JOIN Departments d ON d.department_id = p.department_id
        LEFT JOIN Assignments a ON a.project_id = p.project_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if department_id is not None:
            clauses.append("p.department_id = %s")
            params.append(int(department_id))
        if status is not None:
            clauses.append("p.status = %s")
            params.append(status)
        search_term = str(search).strip() if search is not None else ""
        if search_term:
            if search_term.isdigit():
                clauses.append("(p.project_id = %s OR p.project_name LIKE %s)")
                params.extend([int(search_term), f"%{search_term}%"])
            else:
                clauses.append("p.project_name LIKE %s")
                params.append(f"%{search_term}%")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += """
        GROUP BY p.project_id, p.project_name, p.department_id, d.department_name,
                 p.start_date, p.end_date, p.status, p.budget
        ORDER BY p.project_id ASC
        LIMIT %s OFFSET %s
        """
        params.extend([int(limit), int(offset)])
        return self.fetch_df(sql, tuple(params), schema="oltp", columns=cols)

    @requires_permission("projects.write")
    def update_project(self, project_id: int, **fields: Any) -> bool:
        """Update permitted project attributes after constraint validation."""
        if not fields:
            return False
        unknown = set(fields.keys()) - _UPDATABLE_PROJECT_FIELDS
        if unknown:
            raise ValueError(f"Unsupported project update field(s): {sorted(unknown)}")

        existing = self.get_project(project_id)
        if existing is None:
            return False

        merged = {
            "project_name": fields.get("project_name", existing["project_name"]),
            "department_id": fields.get("department_id", existing["department_id"]),
            "start_date": fields.get("start_date", existing["start_date"]),
            "end_date": fields.get("end_date", existing["end_date"]),
            "status": fields.get("status", existing["status"]),
            "budget": fields.get("budget", existing["budget"]),
        }
        Project(project_id=int(project_id), **merged).validate()

        if "status" in fields and fields["status"] not in VALID_PROJECT_STATUSES:
            raise ValueError(f"Invalid project status: {fields['status']!r}")

        set_clause = ", ".join(f"{col} = %s" for col in fields)
        self.execute_write(
            f"UPDATE Projects SET {set_clause} WHERE project_id = %s",
            (*fields.values(), int(project_id)),
            schema="oltp",
        )
        return self.last_rowcount > 0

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
        """Assign an employee to a project with status, date-window, and overlap validation.

        Concurrency note: Locks the target Employees row and existing Assignments
        for (employee_id, project_id) using ``SELECT ... FOR UPDATE`` inside a
        single OLTP transaction. Because MySQL 8.0 has no cross-row exclusion
        constraint on Assignments, concurrent callers bypassing this manager are
        not constrained at the DDL level.
        """
        start, end = validate_assignment_inputs(
            employee_id=employee_id,
            project_id=project_id,
            role=role,
            allocation_pct=allocation_pct,
            assigned_date=assigned_date,
            end_date=end_date,
        )

        with self.transaction(schema="oltp", dictionary=True) as cur:
            cur.execute(
                "SELECT employee_id, hire_date FROM Employees WHERE employee_id = %s FOR UPDATE",
                (int(employee_id),),
            )
            emp_row = cur.fetchone()

            cur.execute(
                "SELECT project_id, start_date, end_date, status FROM Projects WHERE project_id = %s",
                (int(project_id),),
            )
            proj_row = cur.fetchone()

            cur.execute(
                """
                SELECT assignment_id, assigned_date, end_date
                FROM Assignments
                WHERE employee_id = %s AND project_id = %s
                FOR UPDATE
                """,
                (int(employee_id), int(project_id)),
            )
            existing_rows = cur.fetchall()

            validate_assignment_rules(
                employee=emp_row,
                project=proj_row,
                assigned_date=start,
                end_date=end,
                existing_assignments=existing_rows,
            )

            cur.execute(
                """
                INSERT INTO Assignments (
                    employee_id, project_id, role_on_project,
                    allocation_pct, assigned_date, end_date
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (int(employee_id), int(project_id), str(role).strip(), float(allocation_pct), start, end),
            )
            return int(cur.lastrowid or 0)

    @requires_permission("projects.read")
    def get_project_assignments(
        self,
        project_id: int | None = None,
        limit: int = 200,
        employee_id: int | None = None,
    ) -> pd.DataFrame:
        """Return project assignments filtered by project_id and/or employee_id."""
        if limit <= 0:
            raise ValueError("limit must be positive.")
        cols = (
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
        )
        sql = """
        SELECT
            a.assignment_id, a.project_id, p.project_name, p.status AS project_status,
            a.employee_id, CONCAT(e.first_name, ' ', e.last_name) AS full_name,
            e.job_role, a.role_on_project, a.allocation_pct,
            a.assigned_date, a.end_date
        FROM Assignments a
        INNER JOIN Projects p ON p.project_id = a.project_id
        INNER JOIN Employees e ON e.employee_id = a.employee_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None:
            clauses.append("a.project_id = %s")
            params.append(int(project_id))
        if employee_id is not None:
            clauses.append("a.employee_id = %s")
            params.append(int(employee_id))
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY a.allocation_pct DESC, a.assignment_id ASC LIMIT %s"
        params.append(int(limit))
        return self.fetch_df(sql, tuple(params), schema="oltp", columns=cols)
