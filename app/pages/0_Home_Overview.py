"""Home / Overview page for the Employee Analytics & Data Warehouse System."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.shell import (  # noqa: E402
    APP_SUBTITLE,
    APP_TITLE,
    require_page_access,
    initialize_app_state,
    render_mode_banner,
)

state = initialize_app_state()
if not require_page_access(state, "home.view", "Home / Overview"):
    st.stop()

st.title(f"🏢 {APP_TITLE}")
st.markdown(APP_SUBTITLE)

render_mode_banner(state)

st.divider()

# ---------------------------------------------------------------------------
# Current Application Mode & Connection Summary (no secrets exposed)
# ---------------------------------------------------------------------------
st.subheader("Current Runtime Status")
status_col1, status_col2, status_col3 = st.columns(3)

with status_col1:
    st.markdown('<div class="shell-card">', unsafe_allow_html=True)
    st.markdown("#### Active Mode")
    if state.use_mock:
        st.markdown("**`[DEMO] Mock Mode`**")
        st.caption("In-memory demo store (`USE_MOCK=1`). Changes are not written to MySQL.")
    elif state.is_ready:
        st.markdown("**Real MySQL Database**")
        st.caption("Connected via `DatabaseConnection` Singleton and `.env` / `st.secrets`.")
    else:
        st.markdown("**Real MySQL (Unavailable)**")
        st.caption(state.error_title or "Configuration or connection issue.")
    st.markdown("</div>", unsafe_allow_html=True)

with status_col2:
    st.markdown('<div class="shell-card">', unsafe_allow_html=True)
    st.markdown("#### Configured Schemas")
    if state.use_mock:
        st.markdown("`in-memory demo store`")
        st.caption("Simulates OLTP operational data and Star Schema analytics views.")
    elif state.config_summary:
        st.markdown(
            f"- Staging: `{state.config_summary['staging_schema']}`\n"
            f"- OLTP: `{state.config_summary['oltp_schema']}`\n"
            f"- DWH: `{state.config_summary['dwh_schema']}`"
        )
    else:
        st.markdown("Not configured")
        st.caption("Provide valid MySQL configuration or set `USE_MOCK=1`.")
    st.markdown("</div>", unsafe_allow_html=True)

with status_col3:
    st.markdown('<div class="shell-card">', unsafe_allow_html=True)
    st.markdown("#### Backend Managers")
    if state.is_ready:
        manager_names = (
            type(state.employee_manager).__name__,
            type(state.project_manager).__name__,
            type(state.review_manager).__name__,
            type(state.analytics_manager).__name__,
        )
        st.markdown(", ".join(f"`{name}`" for name in manager_names))
        st.caption("Cached in `st.session_state` for rerun efficiency.")
    else:
        st.markdown("Not initialized")
        st.caption("Fix the database error above and use **Refresh Connection** in the sidebar.")
    st.markdown("</div>", unsafe_allow_html=True)

st.divider()

# ---------------------------------------------------------------------------
# Project Purpose, Capabilities & Navigation Guidance
# ---------------------------------------------------------------------------
purpose_col, nav_col = st.columns([3, 2])

with purpose_col:
    st.subheader("Project Purpose & Capabilities")
    st.markdown(
        """
        The **Employee Analytics & Data Warehouse System** combines day-to-day HR operations
        with historical workforce reporting built on top of the IBM HR Analytics dataset
        and deterministic synthetic history:

        - **Employee Lifecycle & SCD Type 2 History:** Create and update employee profiles,
          track department/role/compensation transitions in `Employee_History`, and preserve
          point-in-time versions in `Dim_Employee`.
        - **Project & Allocation Tracking:** Manage department projects and enforce valid
          hire-date, project-window, status, and non-overlapping assignment intervals.
        - **Performance Reviews:** Capture employee and optional project-linked evaluations
          within valid employment and `Dim_Date` boundaries.
        - **Star Schema Analytics:** Inspect KPI summaries, Year-over-Year trends,
          department `DENSE_RANK()` top performers, attrition snapshots, and project bottlenecks.
        """
    )

with nav_col:
    st.subheader("Navigation Guidance")
    st.markdown(
        """
        Use the **left sidebar** to switch between workspace pages:

        1. **Home / Overview** *(Current)* — Runtime mode, architecture guide, and status.
        2. **Employee Management** — Employee directory, onboarding, department transfers, and SCD2 history *(next step)*.
        3. **Project Management** — Project portfolio and employee assignment workflows *(next step)*.
        4. **Performance Reviews** — Review submission and employee/project review lookup *(next step)*.
        5. **Analytics Dashboard** — Interactive Plotly workforce charts backed by DWH views *(next step)*.
        """
    )

st.divider()

# ---------------------------------------------------------------------------
# OLTP vs Data Warehouse Architecture
# ---------------------------------------------------------------------------
st.subheader("Architecture: OLTP vs. Data Warehouse (OLAP)")
oltp_col, dwh_col = st.columns(2)

with oltp_col:
    st.markdown('<div class="shell-card">', unsafe_allow_html=True)
    st.markdown("#### Operational Database (`employee_oltp`)")
    st.markdown(
        """
        - **Purpose:** Normalized relational schema designed for reliable inserts, updates,
          and referential integrity during daily HR workflows.
        - **Core Tables:** `Departments`, `Employees`, `Employee_History`, `Projects`,
          `Assignments`, `Reviews`.
        - **Behavior:** Stores the current state of employees, projects, and reviews while
          appending career changes to `Employee_History`.
        """
    )
    st.markdown("</div>", unsafe_allow_html=True)

with dwh_col:
    st.markdown('<div class="shell-card">', unsafe_allow_html=True)
    st.markdown("#### Analytical Data Warehouse (`employee_dwh`)")
    st.markdown(
        """
        - **Purpose:** Dimensional Star Schema optimized for historical slicing, aggregations,
          and trend reporting via SQL stored procedures and views.
        - **Core Tables:** `Dim_Department`, `Dim_Employee` (**SCD Type 2** with
          `start_date`, `end_date`, `is_current`), `Dim_Project` (`-1` = No Project),
          `Dim_Date`, and `Fact_PerformanceReviews`.
        - **Behavior:** Preserves historical employee attributes at each review date without
          overwriting prior snapshots (`employee_staging` feeds OLTP, which feeds DWH).
        """
    )
    st.markdown("</div>", unsafe_allow_html=True)
