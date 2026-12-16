"""Analytics Dashboard page: KPIs, YoY trends, DENSE_RANK top performers, attrition, bottlenecks, and SCD2."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.shell import (  # noqa: E402
    initialize_app_state,
    has_access,
    inject_shell_styles,
    render_mode_banner,
    require_page_access,
    sanitize_error_message,
)
from src.export_utils import (  # noqa: E402
    build_export_filename,
    dataframe_to_csv_bytes,
    executive_summary_to_bytes,
)


# ---------------------------------------------------------------------------
# Cached read-only Star Schema analytics loaders (manager arg prefixed with _
# so Streamlit never hashes/caches manager instances or database connections)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300, show_spinner="Loading KPI summary...")
def _load_kpi_summary(_analytics_mgr: Any, mode_key: str, scope_id: int) -> dict[str, Any]:
    return _analytics_mgr.kpi_summary()


@st.cache_data(ttl=300, show_spinner="Loading Year-over-Year performance trends...")
def _load_yoy_trend(
    _analytics_mgr: Any, mode_key: str, scope_id: int, department: str | None
) -> pd.DataFrame:
    return _analytics_mgr.yoy_performance_trend(department=department)


@st.cache_data(ttl=300, show_spinner="Loading ranked performer summary...")
def _load_top_performers_summary(
    _analytics_mgr: Any, mode_key: str, scope_id: int, top_n: int, department: str | None
) -> dict[str, Any]:
    return _analytics_mgr.top_performers_summary(top_n=top_n, department=department)


@st.cache_data(ttl=300, show_spinner="Loading ranked department performers...")
def _load_top_performers_page(
    _analytics_mgr: Any,
    mode_key: str,
    scope_id: int,
    top_n: int,
    department: str | None,
    limit: int,
    offset: int,
) -> pd.DataFrame:
    return _analytics_mgr.top_performers_by_department(
        top_n=top_n,
        department=department,
        limit=limit,
        offset=offset,
    )


@st.cache_data(ttl=300, show_spinner="Loading department attrition breakdown...")
def _load_attrition_risk(_analytics_mgr: Any, mode_key: str, scope_id: int) -> pd.DataFrame:
    return _analytics_mgr.attrition_risk_by_department()


@st.cache_data(ttl=300, show_spinner="Loading project bottleneck metrics...")
def _load_project_bottlenecks(_analytics_mgr: Any, mode_key: str, scope_id: int) -> pd.DataFrame:
    return _analytics_mgr.project_bottlenecks()


@st.cache_data(ttl=300, show_spinner="Loading career history...")
def _load_scd_history(
    _analytics_mgr: Any, mode_key: str, scope_id: int, employee_id: int
) -> pd.DataFrame:
    return _analytics_mgr.employee_scd_history(employee_id=employee_id)


def clear_analytics_caches() -> None:
    """Clear all cached analytics queries without wiping unrelated session state."""
    for cached_fn in (
        _load_kpi_summary,
        _load_yoy_trend,
        _load_top_performers_summary,
        _load_top_performers_page,
        _load_attrition_risk,
        _load_project_bottlenecks,
        _load_scd_history,
    ):
        cached_fn.clear()


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or pd.isna(val):
        return default
    return int(val)


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or pd.isna(val):
        return default
    return float(val)


def _parse_positive_int(raw_value: str, label: str = "Employee ID") -> int:
    text = str(raw_value).strip()
    if not text or not text.isdigit() or int(text) <= 0:
        raise ValueError(f"{label} must be a positive whole number.")
    return int(text)


def _render_kpi_section(analytics_mgr: Any, mode_key: str, scope_id: int) -> dict[str, Any]:
    st.subheader("A. KPI Overview")
    try:
        kpi = _load_kpi_summary(analytics_mgr, mode_key, scope_id) or {}
    except Exception as exc:
        st.error(f"Failed to load KPI summary: {sanitize_error_message(exc)}")
        return {}

    r1_c1, r1_c2, r1_c3 = st.columns(3)
    r1_c1.metric("Total Employees", f"{_safe_int(kpi.get('total_employees')):,}")
    r1_c2.metric("Total Performance Reviews", f"{_safe_int(kpi.get('total_reviews')):,}")
    r1_c3.metric("Overall Avg Rating", f"{_safe_float(kpi.get('avg_rating')):.2f} / 5.00")

    r2_c1, r2_c2, r2_c3 = st.columns(3)
    r2_c1.metric("Observed Attrition Count", f"{_safe_int(kpi.get('attrition_count')):,}")
    r2_c2.metric("Observed Attrition Rate", f"{_safe_float(kpi.get('attrition_rate')):.2f}%")
    r2_c3.metric("Active Projects", f"{_safe_int(kpi.get('active_projects')):,}")
    return kpi


def _render_yoy_section(
    analytics_mgr: Any,
    emp_mgr: Any,
    mode_key: str,
    scope_id: int,
) -> None:
    st.subheader("Year-over-Year Performance Trend")
    dept_names: list[str] = []
    if emp_mgr is not None:
        try:
            dept_names = [str(d["department_name"]) for d in emp_mgr.list_departments()]
        except Exception:
            dept_names = []

    dept_options = ["All Departments", *sorted(set(dept_names))]
    selected_dept = st.selectbox(
        "Filter YoY Trend by Department",
        options=dept_options,
        index=0,
        key="dash_yoy_dept",
    )
    dept_param = None if selected_dept == "All Departments" else selected_dept

    try:
        df_yoy = _load_yoy_trend(analytics_mgr, mode_key, scope_id, dept_param)
    except Exception as exc:
        st.error(f"Failed to load Year-over-Year trend: {sanitize_error_message(exc)}")
        return

    if df_yoy.empty:
        st.info("No Year-over-Year performance review data available for the selected department.")
        return

    plot_df = df_yoy.copy()
    plot_df["year"] = pd.to_numeric(plot_df["year"], errors="coerce")
    plot_df["avg_rating"] = pd.to_numeric(plot_df["avg_rating"], errors="coerce")
    plot_df = plot_df.dropna(subset=["year", "avg_rating"]).sort_values(["year", "department_name"])

    if plot_df.empty:
        st.info("No numeric Year-over-Year ratings available to plot.")
        return

    hover_cols = [c for c in ("review_count", "prev_year_avg_rating", "yoy_rating_delta") if c in plot_df.columns]
    fig = px.line(
        plot_df,
        x="year",
        y="avg_rating",
        color="department_name",
        markers=True,
        hover_data=hover_cols,
        labels={
            "year": "Calendar Year",
            "avg_rating": "Average Performance Rating",
            "department_name": "Department",
        },
        title="Year-over-Year Average Performance Rating (Point-in-Time Department Attribution)",
    )
    fig.update_xaxes(dtick=1)
    fig.update_yaxes(range=[1.0, 5.2])
    st.plotly_chart(fig, use_container_width=True)

    with st.expander("View yearly performance details"):
        st.dataframe(
            df_yoy.rename(
                columns={
                    "year": "Year",
                    "department_name": "Department",
                    "review_count": "Review Count",
                    "avg_rating": "Average Rating",
                    "prev_year_avg_rating": "Previous Year Average Rating",
                    "yoy_rating_delta": "Change from Previous Year",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.download_button(
        "Export YoY CSV",
        data=dataframe_to_csv_bytes(df_yoy),
        file_name=build_export_filename("yoy_performance_trend", "csv"),
        mime="text/csv",
        key="download_yoy_csv",
    )


def _render_top_performers_section(
    analytics_mgr: Any,
    emp_mgr: Any,
    mode_key: str,
    scope_id: int,
) -> None:
    st.subheader("Top Performing Employees by Department")
    st.caption(
        "Employees with the same performance level are shown together. Use the controls to choose "
        "which departments and performance levels to include."
    )

    dept_names: list[str] = []
    if emp_mgr is not None:
        try:
            dept_names = [str(d["department_name"]) for d in emp_mgr.list_departments()]
        except Exception:
            dept_names = []

    c1, c2, c3 = st.columns([1, 2, 1])
    with c1:
        top_n = st.number_input(
            "Top Performance Levels", min_value=1, max_value=10, value=3, step=1, key="dash_top_n"
        )
    with c2:
        dept_list = ["All Departments", *sorted(set(dept_names))]
        selected_dept = st.selectbox("Department Filter", options=dept_list, index=0, key="dash_top_dept")
    with c3:
        page_size = st.selectbox("Rows per Page", options=[25, 50, 100], index=0, key="dash_top_page_size")

    dept_param = None if selected_dept == "All Departments" else selected_dept
    try:
        summary = _load_top_performers_summary(analytics_mgr, mode_key, scope_id, int(top_n), dept_param)
    except Exception as exc:
        st.error(f"Failed to load top performers summary: {sanitize_error_message(exc)}")
        return

    total_rows = _safe_int((summary or {}).get("total_rows"), 0)
    if total_rows == 0:
        st.info("No top-performer records available.")
        return

    filter_sig = (int(top_n), selected_dept, int(page_size))
    if st.session_state.get("dash_top_filter_sig") != filter_sig:
        st.session_state["dash_top_filter_sig"] = filter_sig
        st.session_state["dash_top_page"] = 1

    total_pages = max(1, (total_rows + int(page_size) - 1) // int(page_size))
    page_num = min(int(st.session_state.get("dash_top_page", 1)), total_pages)
    offset = (page_num - 1) * int(page_size)

    try:
        page_df = _load_top_performers_page(
            analytics_mgr, mode_key, scope_id, int(top_n), dept_param, int(page_size), offset
        )
    except Exception as exc:
        st.error(f"Failed to load top performers page: {sanitize_error_message(exc)}")
        return

    if page_df.empty:
        st.info(f"No ranked performers found for {selected_dept}.")
        return

    rank_counts = (summary or {}).get("rank_counts") or {}
    rank_summary = ", ".join(f"Rank {int(r)}: {int(cnt):,}" for r, cnt in sorted(rank_counts.items()))
    if total_rows > len(page_df):
        st.info(
            f"**Showing employees across the top {int(top_n)} performance levels** "
            f"({rank_summary}). Showing employees **{offset + 1:,}–{offset + len(page_df):,}**; "
            f"**{total_rows - (offset + len(page_df)):,}** more employees are available.",
            icon="ℹ️",
        )
    else:
        st.caption(f"Showing all {total_rows:,} employees in the selected performance levels ({rank_summary}).")

    nav_l, nav_m, nav_r = st.columns([1, 2, 1])
    with nav_l:
        if st.button("Previous Page", disabled=page_num <= 1, key="dash_top_prev"):
            st.session_state["dash_top_page"] = max(1, page_num - 1)
            st.rerun()
    with nav_m:
        st.caption(f"Page {page_num} of {total_pages}")
    with nav_r:
        if st.button("Next Page", disabled=page_num >= total_pages, key="dash_top_next"):
            st.session_state["dash_top_page"] = min(total_pages, page_num + 1)
            st.rerun()

    display_df = page_df.rename(
        columns={
            "department_name": "Department",
            "employee_id": "Employee ID",
            "full_name": "Employee",
            "review_count": "Review Count",
            "avg_rating": "Average Rating",
            "rank_in_dept": "Performance Rank",
        }
    )
    st.dataframe(display_df, use_container_width=True, hide_index=True)
    st.download_button(
        "Export Current Page CSV",
        data=dataframe_to_csv_bytes(display_df),
        file_name=build_export_filename("top_performers_page", "csv"),
        mime="text/csv",
        key="download_top_performers_csv",
    )


def _render_attrition_section(analytics_mgr: Any, mode_key: str, scope_id: int) -> pd.DataFrame:
    st.subheader("Employee Departures by Department")
    st.info(
        "These metrics summarize observed employee departures and review satisfaction. "
        "They describe past data and do not predict future attrition.",
        icon="ℹ️",
    )

    try:
        df_attr = _load_attrition_risk(analytics_mgr, mode_key, scope_id)
    except Exception as exc:
        st.error(f"Failed to load attrition breakdown: {sanitize_error_message(exc)}")
        return pd.DataFrame()

    if df_attr.empty:
        st.info("No department attrition data available.")
        return df_attr

    plot_df = df_attr.copy()
    plot_df["attrition_rate"] = pd.to_numeric(plot_df["attrition_rate"], errors="coerce").fillna(0.0)
    hover_cols = [
        c
        for c in (
            "headcount",
            "attrition_count",
            "overtime_pct",
            "avg_satisfaction",
            "avg_work_life_balance",
            "avg_environment_satisfaction",
        )
        if c in plot_df.columns
    ]
    fig = px.bar(
        plot_df,
        x="department_name",
        y="attrition_rate",
        color="department_name",
        text="attrition_rate",
        hover_data=hover_cols,
        labels={"department_name": "Department", "attrition_rate": "Observed Attrition Rate (%)"},
        title="Employee Departure Rate by Department (%)",
    )
    fig.update_traces(texttemplate="%{text:.2f}%", textposition="outside")
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig, use_container_width=True)

    st.dataframe(
        df_attr.rename(
            columns={
                "department_name": "Department",
                "headcount": "Employees",
                "attrition_count": "Departures",
                "attrition_rate": "Departure Rate (%)",
                "overtime_pct": "Overtime (%)",
                "avg_satisfaction": "Average Satisfaction",
                "avg_work_life_balance": "Average Work-Life Balance",
                "avg_environment_satisfaction": "Average Environment Satisfaction",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "Export Attrition CSV",
        data=dataframe_to_csv_bytes(df_attr),
        file_name=build_export_filename("attrition_risk_by_department", "csv"),
        mime="text/csv",
        key="download_attrition_csv",
    )
    return df_attr


def _render_bottlenecks_section(analytics_mgr: Any, mode_key: str, scope_id: int) -> pd.DataFrame:
    st.subheader("Project Staffing Insights")
    st.caption(
        "Compares project staffing with review activity. Projects without assignments or reviews may show blank values."
    )

    try:
        df_proj = _load_project_bottlenecks(analytics_mgr, mode_key, scope_id)
    except Exception as exc:
        st.error(f"Failed to load project bottlenecks: {sanitize_error_message(exc)}")
        return pd.DataFrame()

    if df_proj.empty:
        st.info("No project bottleneck analytics available.")
        return df_proj

    plot_df = df_proj.copy()
    plot_df["plot_alloc"] = pd.to_numeric(plot_df["avg_allocation_pct"], errors="coerce").fillna(0.0)
    hover_cols = [
        c
        for c in ("status", "assigned_count", "avg_allocation_pct", "review_count", "review_coverage_pct", "avg_rating")
        if c in plot_df.columns
    ]
    fig = px.bar(
        plot_df,
        x="plot_alloc",
        y="project_name",
        color="bottleneck_indicator",
        orientation="h",
        hover_data=hover_cols,
        labels={
            "plot_alloc": "Average Allocation (%)",
            "project_name": "Project",
            "bottleneck_indicator": "Indicator",
        },
        title="Project Allocation & Bottleneck Indicators",
    )
    fig.update_layout(yaxis={"categoryorder": "total ascending"})
    st.plotly_chart(fig, use_container_width=True)

    st.dataframe(
        df_proj.rename(
            columns={
                "project_id": "Project ID",
                "project_name": "Project",
                "status": "Status",
                "assigned_count": "Assigned Employees",
                "avg_allocation_pct": "Average Allocation (%)",
                "review_count": "Review Count",
                "review_coverage_pct": "Review Coverage (%)",
                "avg_rating": "Average Rating",
                "workload_rank": "Workload Rank",
                "bottleneck_indicator": "Bottleneck Indicator",
            }
        ),
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "Export Bottlenecks CSV",
        data=dataframe_to_csv_bytes(df_proj),
        file_name=build_export_filename("project_bottlenecks", "csv"),
        mime="text/csv",
        key="download_bottlenecks_csv",
    )
    return df_proj


def _render_scd2_section(analytics_mgr: Any, mode_key: str, scope_id: int, use_mock: bool) -> None:
    st.subheader("Employee Career History")
    st.caption(
        "Review an employee's previous and current department, role, and compensation details."
    )

    default_emp_id = "9001" if use_mock else "35"
    emp_id_raw = st.text_input(
        "Employee ID",
        value=default_emp_id,
        key="dash_scd_emp_id",
        placeholder="Enter an employee ID",
    )
    try:
        emp_id = _parse_positive_int(emp_id_raw, "Employee ID")
    except ValueError as exc:
        st.error(sanitize_error_message(exc))
        return

    try:
        df_scd = _load_scd_history(analytics_mgr, mode_key, scope_id, emp_id)
    except Exception as exc:
        st.error(f"Could not load career history for employee {emp_id}: {sanitize_error_message(exc)}")
        return

    if df_scd.empty:
        st.info(f"No career history was found for employee {emp_id}.")
        return

    display_df = df_scd.copy()
    display_df["Status"] = display_df["is_current"].apply(
        lambda flag: "Current" if int(flag) == 1 else "Previous"
    )
    display_df = display_df.drop(
        columns=["employee_key", "department_id", "is_current", "snapshot_source_note"],
        errors="ignore",
    ).rename(
        columns={
            "version_number": "Version",
            "employee_id": "Employee ID",
            "full_name": "Employee",
            "department_name": "Department",
            "job_role": "Job Role",
            "job_level": "Job Level",
            "monthly_income": "Monthly Income",
            "attrition": "Attrition",
            "overtime": "Overtime",
            "start_date": "Effective From",
            "end_date": "Effective Until",
        }
    )
    st.dataframe(display_df, use_container_width=True, hide_index=True)
    st.download_button(
        "Export Career History CSV",
        data=dataframe_to_csv_bytes(display_df),
        file_name=build_export_filename(f"employee_{emp_id}_career_history", "csv"),
        mime="text/csv",
        key="download_scd2_csv",
    )


def render_page() -> None:
    """Render workforce analytics."""
    inject_shell_styles()
    state = initialize_app_state()

    render_mode_banner(state)
    if not require_page_access(state, "analytics.kpi", "Analytics Dashboard"):
        return

    hdr_col, btn_col = st.columns([4, 1])
    with hdr_col:
        st.title("📊 Analytics Dashboard")
        st.caption(
            "Explore workforce trends, employee performance, attrition, project staffing, and career history."
        )
    with btn_col:
        st.write("")
        if st.button("Refresh Analytics Data", use_container_width=True, key="analytics_refresh_btn"):
            clear_analytics_caches()
            st.rerun()
        exec_summary_slot = st.empty()

    if not state.is_ready or state.analytics_manager is None:
        st.info(
            "Analytics are temporarily unavailable. Please try again or contact an administrator."
        )
        return

    analytics_mgr = state.analytics_manager
    emp_mgr = state.employee_manager
    mode_key = "mock" if state.use_mock else "real"
    scope_id = state.generation

    kpi_data = _render_kpi_section(analytics_mgr, mode_key, scope_id)
    attrition_df: pd.DataFrame | None = None
    bottlenecks_df: pd.DataFrame | None = None

    if has_access(state, "analytics.full"):
        st.divider()
        _render_yoy_section(analytics_mgr, emp_mgr, mode_key, scope_id)
        st.divider()
        _render_top_performers_section(analytics_mgr, emp_mgr, mode_key, scope_id)
        st.divider()
        attrition_df = _render_attrition_section(analytics_mgr, mode_key, scope_id)
    if has_access(state, "analytics.project"):
        st.divider()
        bottlenecks_df = _render_bottlenecks_section(analytics_mgr, mode_key, scope_id)
    if has_access(state, "analytics.scd"):
        st.divider()
        _render_scd2_section(analytics_mgr, mode_key, scope_id, state.use_mock)

    exec_summary_slot.download_button(
        "Download Executive Summary",
        data=executive_summary_to_bytes(
            kpi_data,
            attrition_df,
            bottlenecks_df,
            mode_label=state.mode_label,
        ),
        file_name=build_export_filename("executive_analytics_summary", "md"),
        mime="text/markdown",
        use_container_width=True,
        key="download_exec_summary",
    )


render_page()
