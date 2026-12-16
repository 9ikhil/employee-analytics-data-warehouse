"""OLTP Performance Review manager."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pandas as pd

from src.entities._helpers import coerce_date, validate_review_dates
from src.entities.review import Review
from src.managers.base_manager import BaseManager
from src.permissions import requires_permission

logger = logging.getLogger(__name__)

_UPDATABLE_REVIEW_FIELDS: frozenset[str] = frozenset(
    {
        "project_id",
        "review_date",
        "performance_rating",
        "job_satisfaction",
        "work_life_balance",
        "environment_satisfaction",
        "reviewer_comments",
    }
)


class ReviewManager(BaseManager):
    """Data access manager for employee_oltp.Reviews."""

    @requires_permission("reviews.submit")
    def submit_review(self, r: Review) -> int:
        """Validate ratings and dates against employee hire_date & Dim_Date, then insert."""
        r.validate()
        emp = self.fetch_one(
            "SELECT employee_id, hire_date FROM Employees WHERE employee_id = %s",
            (int(r.employee_id),),
            schema="oltp",
        )
        validate_review_dates(emp, r.review_date)

        sql = """
        INSERT INTO Reviews (
            employee_id, project_id, review_date, performance_rating,
            job_satisfaction, work_life_balance, environment_satisfaction,
            reviewer_comments
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        params = (
            int(r.employee_id),
            int(r.project_id) if r.project_id is not None else None,
            r.review_date,
            int(r.performance_rating),
            int(r.job_satisfaction),
            int(r.work_life_balance),
            int(r.environment_satisfaction),
            r.reviewer_comments,
        )
        review_id = self.execute_write(sql, params, schema="oltp")
        logger.info("Submitted review_id=%d for employee_id=%d", review_id, r.employee_id)
        return review_id

    @requires_permission("reviews.read")
    def get_review(self, review_id: int) -> dict[str, Any] | None:
        """Fetch a single performance review by review_id."""
        sql = """
        SELECT
            r.review_id, r.employee_id,
            CONCAT(e.first_name, ' ', e.last_name) AS employee_name,
            r.project_id, p.project_name, r.review_date,
            r.performance_rating, r.job_satisfaction, r.work_life_balance,
            r.environment_satisfaction, r.reviewer_comments
        FROM Reviews r
        INNER JOIN Employees e ON e.employee_id = r.employee_id
        LEFT JOIN Projects p ON p.project_id = r.project_id
        WHERE r.review_id = %s
        """
        return self.fetch_one(sql, (int(review_id),), schema="oltp")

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
        """List reviews with optional employee, project, and review_date range filters."""
        if limit <= 0 or offset < 0:
            raise ValueError("limit must be positive and offset must be non-negative.")

        parsed_start = coerce_date(start_date, "start_date") if start_date is not None else None
        parsed_end = coerce_date(end_date, "end_date") if end_date is not None else None
        if parsed_start is not None and parsed_end is not None and parsed_end < parsed_start:
            raise ValueError("end_date cannot be earlier than start_date.")

        cols = (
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
        )
        sql = """
        SELECT
            r.review_id, r.employee_id,
            CONCAT(e.first_name, ' ', e.last_name) AS employee_name,
            r.project_id, p.project_name, r.review_date,
            r.performance_rating, r.job_satisfaction, r.work_life_balance,
            r.environment_satisfaction, r.reviewer_comments
        FROM Reviews r
        INNER JOIN Employees e ON e.employee_id = r.employee_id
        LEFT JOIN Projects p ON p.project_id = r.project_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if employee_id is not None:
            clauses.append("r.employee_id = %s")
            params.append(int(employee_id))
        if project_id is not None:
            clauses.append("r.project_id = %s")
            params.append(int(project_id))
        if parsed_start is not None:
            clauses.append("r.review_date >= %s")
            params.append(parsed_start)
        if parsed_end is not None:
            clauses.append("r.review_date <= %s")
            params.append(parsed_end)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY r.review_date DESC, r.review_id DESC LIMIT %s OFFSET %s"
        params.extend([int(limit), int(offset)])
        return self.fetch_df(sql, tuple(params), schema="oltp", columns=cols)

    @requires_permission("reviews.write")
    def update_review(self, review_id: int, **fields: Any) -> bool:
        """Update permitted review attributes after full Review validation."""
        if not fields:
            return False
        unknown = set(fields.keys()) - _UPDATABLE_REVIEW_FIELDS
        if unknown:
            raise ValueError(f"Unsupported review update field(s): {sorted(unknown)}")

        existing = self.get_review(review_id)
        if existing is None:
            return False

        merged = {
            "employee_id": existing["employee_id"],
            "project_id": fields.get("project_id", existing["project_id"]),
            "review_date": fields.get("review_date", existing["review_date"]),
            "performance_rating": fields.get("performance_rating", existing["performance_rating"]),
            "job_satisfaction": fields.get("job_satisfaction", existing["job_satisfaction"]),
            "work_life_balance": fields.get("work_life_balance", existing["work_life_balance"]),
            "environment_satisfaction": fields.get(
                "environment_satisfaction", existing["environment_satisfaction"]
            ),
            "reviewer_comments": fields.get("reviewer_comments", existing["reviewer_comments"]),
        }
        validated_rev = Review(review_id=int(review_id), **merged)
        emp = self.fetch_one(
            "SELECT employee_id, hire_date FROM Employees WHERE employee_id = %s",
            (int(existing["employee_id"]),),
            schema="oltp",
        )
        validate_review_dates(emp, validated_rev.review_date)

        update_params = dict(fields)
        if "review_date" in update_params:
            update_params["review_date"] = validated_rev.review_date

        set_clause = ", ".join(f"{col} = %s" for col in update_params)
        self.execute_write(
            f"UPDATE Reviews SET {set_clause} WHERE review_id = %s",
            (*update_params.values(), int(review_id)),
            schema="oltp",
        )
        return self.last_rowcount > 0
