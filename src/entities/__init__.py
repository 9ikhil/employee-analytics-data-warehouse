"""Domain entity dataclasses."""

from src.entities.employee import Employee
from src.entities.project import Project
from src.entities.review import Review
from src.entities.user import AuthenticatedUser

__all__ = ["AuthenticatedUser", "Employee", "Project", "Review"]
