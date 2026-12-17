"""OLTP Employee manager with transactional SCD Type 2 history integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any, overload, Literal

import pandas as pd

from src.db_manager import DatabaseError
from src.entities.employee import Employee
from src.managers.base_manager import BaseManager
from src.permissions import requires_any_permission, requires_permission

logger = logging.getLogger(__name__)


class SCD2SyncError(DatabaseError):
    """Raised when OLTP write committed cleanly but DWH SCD2 sync failed."""

    def __init__(self, message: str, *, employee_id: int) -> None:
        super().__init__(message)
        self.employee_id = employee_id
        self.oltp_committed = True
        self.dwh_synced = False


@dataclass(frozen=True)
class DepartmentChangeResult:
    """Detailed outcome for department/career updates across OLTP and DWH."""

    updated: bool
    oltp_committed: bool
    dwh_synced: bool
    error_message: str | None = None

_UPDATABLE_EMPLOYEE_FIELDS: frozenset[str] = frozenset(
    {
        "first_name",
        "last_name",
        "age",
        "gender",
        "marital_status",
        "education",
        "job_role",
        "job_level",
        "monthly_income",
        "years_at_company",
        "attrition",
        "overtime",
        "department_id",
        "manager_id",
    }
)

_SCD2_CAREER_FIELDS: frozenset[str] = frozenset(
    {"department_id", "job_role", "job_level", "monthly_income"}
)
_SCD2_DIRECT_FIELDS: frozenset[str] = frozenset(
    {"first_name", "last_name", "attrition", "overtime"}
)


class EmployeeManager(BaseManager):
    """Data access manager for employee_oltp.Employees and SCD2 sync."""

    @requires_permission("employees.write")
    def add_employee(self, emp: Employee, sync_dwh: bool = True) -> int:
        """Validate and insert a new employee into OLTP, returning employee_id."""
        emp.validate()
        params = (
            emp.first_name,
            emp.last_name,
            int(emp.age),
            emp.gender,
            emp.marital_status,
            int(emp.education),
            emp.job_role,
            int(emp.job_level),
            float(emp.monthly_income),
            emp.hire_date,
            int(emp.years_at_company),
            emp.attrition,
            emp.overtime,
            int(emp.department_id),
            emp.manager_id,
        )
        if emp.employee_id is not None:
            sql = """
            INSERT INTO Employees (
                employee_id, first_name, last_name, age, gender, marital_status,
                education, job_role, job_level, monthly_income, hire_date,
                years_at_company, attrition, overtime, department_id, manager_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            new_id = self.execute_write(sql, (int(emp.employee_id), *params), schema="oltp")
            employee_id = int(emp.employee_id) if new_id == 0 else new_id
        else:
            sql = """
            INSERT INTO Employees (
                first_name, last_name, age, gender, marital_status,
                education, job_role, job_level, monthly_income, hire_date,
                years_at_company, attrition, overtime, department_id, manager_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            employee_id = self.execute_write(sql, params, schema="oltp")

        if sync_dwh:
            try:
                self.call_procedure("sp_scd2_dim_employee_single", (employee_id,), schema="dwh")
            except Exception as exc:
                raise SCD2SyncError(
                    f"Employee {employee_id} inserted into OLTP, but DWH SCD2 sync failed: {exc}",
                    employee_id=employee_id,
                ) from exc

        logger.info("Added employee_id=%d (%s)", employee_id, emp.full_name)
        return employee_id

    @requires_permission("employees.profile.read")
    def get_employee(self, employee_id: int) -> dict[str, Any] | None:
        """Fetch a single employee record joined with department_name."""
        sql = """
        SELECT
            e.employee_id, e.first_name, e.last_name, e.age, e.gender,
            e.marital_status, e.education, e.job_role, e.job_level,
            e.monthly_income, e.hire_date, e.years_at_company, e.attrition,
            e.overtime, e.department_id, d.department_name, e.manager_id,
            e.created_at, e.updated_at
        FROM Employees e
        INNER JOIN Departments d ON d.department_id = e.department_id
        WHERE e.employee_id = %s
        """
        return self.fetch_one(sql, (int(employee_id),), schema="oltp")

    @requires_permission("projects.write")
    def get_employee_assignment_profile(self, employee_id: int) -> dict[str, Any] | None:
        """Return only the employee fields needed for assignment validation."""
        return self.fetch_one(
            """
            SELECT e.employee_id, e.first_name, e.last_name, e.job_role,
                   e.hire_date, e.department_id, d.department_name
            FROM Employees e
            INNER JOIN Departments d ON d.department_id = e.department_id
            WHERE e.employee_id = %s
            """,
            (int(employee_id),),
            schema="oltp",
        )

    @requires_permission("reviews.submit")
    def get_employee_review_profile(self, employee_id: int) -> dict[str, Any] | None:
        """Return only the employee fields needed when submitting a review."""
        return self.fetch_one(
            """
            SELECT e.employee_id, e.first_name, e.last_name,
                   e.hire_date, e.department_id, d.department_name
            FROM Employees e
            INNER JOIN Departments d ON d.department_id = e.department_id
            WHERE e.employee_id = %s
            """,
            (int(employee_id),),
            schema="oltp",
        )

    @requires_permission("employees.directory.read")
    def list_employees(
        self,
        department_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
        search: str | None = None,
    ) -> pd.DataFrame:
        """List employees with optional department filter, ID/name search, and pagination."""
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative.")

        cols = (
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
        )
        base_sql = """
        SELECT
            e.employee_id, e.first_name, e.last_name, e.department_id,
            d.department_name, e.job_role, e.job_level, e.monthly_income,
            e.hire_date, e.attrition, e.overtime
        FROM Employees e
        INNER JOIN Departments d ON d.department_id = e.department_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if department_id is not None:
            clauses.append("e.department_id = %s")
            params.append(int(department_id))
        search_term = str(search).strip() if search is not None else ""
        if search_term:
            if search_term.isdigit():
                clauses.append("e.employee_id = %s")
                params.append(int(search_term))
            else:
                like_pattern = f"%{search_term}%"
                clauses.append(
                    "(e.first_name LIKE %s OR e.last_name LIKE %s "
                    "OR CONCAT(e.first_name, ' ', e.last_name) LIKE %s)"
                )
                params.extend([like_pattern, like_pattern, like_pattern])
        if clauses:
            base_sql += " WHERE " + " AND ".join(clauses)
        base_sql += " ORDER BY e.employee_id ASC LIMIT %s OFFSET %s"
        params.extend([int(limit), int(offset)])
        return self.fetch_df(base_sql, tuple(params), schema="oltp", columns=cols)

    @requires_permission("employees.write")
    def update_employee(self, employee_id: int, sync_dwh: bool = True, **fields: Any) -> bool:
        """Update permitted OLTP fields; records history and syncs SCD2 when tracked fields change."""
        if not fields:
            return False
        unknown = set(fields.keys()) - _UPDATABLE_EMPLOYEE_FIELDS
        if unknown:
            raise ValueError(f"Unsupported employee update field(s): {sorted(unknown)}")

        career_changed = False
        scd_changed = False
        with self.transaction(schema="oltp", dictionary=True) as cur:
            cur.execute(
                """
                SELECT employee_id, first_name, last_name, age, gender, marital_status,
                       education, job_role, job_level, monthly_income, attrition,
                       overtime, department_id, manager_id
                FROM Employees
                WHERE employee_id = %s
                FOR UPDATE
                """,
                (int(employee_id),),
            )
            current = cur.fetchone()
            if current is None:
                return False

            updates = {k: v for k, v in fields.items() if current.get(k) != v}
            if not updates:
                return False

            # Validate merged state via Employee entity rules before writing
            if "monthly_income" in updates and float(updates["monthly_income"]) <= 0:
                raise ValueError("monthly_income must be positive.")
            if "job_level" in updates and not (1 <= int(updates["job_level"]) <= 5):
                raise ValueError("job_level must be between 1 and 5.")
            if "attrition" in updates and str(updates["attrition"]).upper() not in {"Y", "N"}:
                raise ValueError("attrition must be 'Y' or 'N'.")
            if "overtime" in updates and str(updates["overtime"]).upper() not in {"Y", "N"}:
                raise ValueError("overtime must be 'Y' or 'N'.")

            career_changed = bool(set(updates.keys()) & _SCD2_CAREER_FIELDS)
            scd_changed = career_changed or bool(set(updates.keys()) & _SCD2_DIRECT_FIELDS)

            if career_changed:
                cur.execute(
                    """
                    INSERT INTO Employee_History (
                        employee_id, department_id, job_role, job_level,
                        monthly_income, effective_date
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        int(employee_id),
                        int(current["department_id"]),
                        current["job_role"],
                        int(current["job_level"]),
                        float(current["monthly_income"]),
                        date.today(),
                    ),
                )

            set_clause = ", ".join(f"{col} = %s" for col in updates)
            cur.execute(
                f"UPDATE Employees SET {set_clause} WHERE employee_id = %s",
                (*updates.values(), int(employee_id)),
            )

        if sync_dwh and scd_changed:
            try:
                self.call_procedure("sp_scd2_dim_employee_single", (int(employee_id),), schema="dwh")
            except Exception as exc:
                raise SCD2SyncError(
                    f"Employee {employee_id} updated in OLTP, but DWH SCD2 sync failed: {exc}",
                    employee_id=int(employee_id),
                ) from exc
        return True

    @overload
    def update_employee_department(
        self,
        employee_id: int,
        new_department_id: int,
        new_job_role: str | None = None,
        new_salary: float | None = None,
        new_job_level: int | None = None,
        effective_date: date | str | None = None,
        *,
        return_details: Literal[False] = False,
    ) -> bool: ...

    @overload
    def update_employee_department(
        self,
        employee_id: int,
        new_department_id: int,
        new_job_role: str | None = None,
        new_salary: float | None = None,
        new_job_level: int | None = None,
        effective_date: date | str | None = None,
        *,
        return_details: Literal[True],
    ) -> DepartmentChangeResult: ...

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
        """Atomically log prior state in Employee_History, update OLTP, and call SCD2 proc."""
        if int(new_department_id) <= 0:
            raise ValueError("new_department_id must be a positive integer.")
        if new_salary is not None and float(new_salary) <= 0:
            raise ValueError("new_salary must be positive.")
        if new_job_level is not None and not (1 <= int(new_job_level) <= 5):
            raise ValueError("new_job_level must be between 1 and 5.")

        eff_date = (
            date.fromisoformat(effective_date)
            if isinstance(effective_date, str)
            else (effective_date or date.today())
        )

        with self.transaction(schema="oltp", dictionary=True) as cur:
            cur.execute(
                """
                SELECT employee_id, department_id, job_role, job_level, monthly_income
                FROM Employees
                WHERE employee_id = %s
                FOR UPDATE
                """,
                (int(employee_id),),
            )
            current = cur.fetchone()
            if current is None:
                return DepartmentChangeResult(False, False, False) if return_details else False

            target_dept = int(new_department_id)
            target_role = new_job_role.strip() if new_job_role is not None else current["job_role"]
            target_level = int(new_job_level) if new_job_level is not None else int(current["job_level"])
            target_salary = (
                float(new_salary) if new_salary is not None else float(current["monthly_income"])
            )

            if (
                int(current["department_id"]) == target_dept
                and current["job_role"] == target_role
                and int(current["job_level"]) == target_level
                and float(current["monthly_income"]) == target_salary
            ):
                return DepartmentChangeResult(False, False, False) if return_details else False

            # Preserve the prior OLTP career state in Employee_History before updating Employees
            cur.execute(
                """
                INSERT INTO Employee_History (
                    employee_id, department_id, job_role, job_level,
                    monthly_income, effective_date
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    int(employee_id),
                    int(current["department_id"]),
                    current["job_role"],
                    int(current["job_level"]),
                    float(current["monthly_income"]),
                    eff_date,
                ),
            )

            cur.execute(
                """
                UPDATE Employees
                SET department_id = %s,
                    job_role = %s,
                    job_level = %s,
                    monthly_income = %s
                WHERE employee_id = %s
                """,
                (target_dept, target_role, target_level, target_salary, int(employee_id)),
            )

        # OLTP transaction is committed; invoke DWH SCD2 sync separately and report accurately
        try:
            self.call_procedure("sp_scd2_dim_employee_single", (int(employee_id),), schema="dwh")
        except Exception as exc:
            logger.error(
                "OLTP department update committed for employee_id=%d, but DWH SCD2 sync failed: %s",
                employee_id,
                exc,
            )
            if return_details:
                return DepartmentChangeResult(
                    updated=True,
                    oltp_committed=True,
                    dwh_synced=False,
                    error_message=str(exc),
                )
            raise SCD2SyncError(
                f"OLTP department change committed for employee_id={employee_id}, "
                f"but DWH SCD2 synchronization failed: {exc}",
                employee_id=int(employee_id),
            ) from exc

        logger.info("Updated department/role/salary for employee_id=%d and synced SCD2", employee_id)
        return DepartmentChangeResult(True, True, True) if return_details else True

    @requires_permission("employees.write")
    def delete_employee(self, employee_id: int) -> bool:
        """Delete an employee from OLTP by ID, returning True if a row was removed."""
        self.execute_write(
            "DELETE FROM Employees WHERE employee_id = %s",
            (int(employee_id),),
            schema="oltp",
        )
        return self.last_rowcount > 0

    @requires_any_permission("employees.directory.read", "analytics.full")
    def list_departments(self) -> list[dict[str, Any]]:
        """Return all OLTP departments sorted by department_id."""
        return self.fetch_all(
            "SELECT department_id, department_name FROM Departments ORDER BY department_id ASC",
            schema="oltp",
        )

    @requires_any_permission("employees.scd.read", "analytics.scd")
    def get_employee_scd_history(self, employee_id: int) -> pd.DataFrame:
        """Retrieve chronological SCD Type 2 versions for an employee from the DWH view."""
        cols = (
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
        )
        sql = """
        SELECT
            employee_key, employee_id, full_name, version_number,
            department_id, department_name, job_role, job_level,
            monthly_income, attrition, overtime, start_date, end_date,
            is_current, snapshot_source_note
        FROM vw_employee_scd_history
        WHERE employee_id = %s
        ORDER BY start_date ASC, employee_key ASC
        """
        return self.fetch_df(sql, (int(employee_id),), schema="dwh", columns=cols)
