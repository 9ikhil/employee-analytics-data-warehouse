"""Pure export utilities for CSV serialization and Executive Summary generation.

Designed for zero extra database load: every helper operates strictly on
in-memory dicts and DataFrames already fetched and cached by the dashboard.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, Sequence

import pandas as pd

_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_]+")


def build_export_filename(
    prefix: str,
    extension: str = "csv",
    export_date: date | datetime | None = None,
) -> str:
    """Build a clean, timestamped filename like ``yoy_performance_trend_20261216.csv``."""
    slug = _SAFE_SLUG_RE.sub("_", str(prefix).strip().lower()).strip("_") or "export"
    ext = str(extension).strip().lstrip(".").lower() or "csv"
    if isinstance(export_date, datetime):
        stamp = export_date.strftime("%Y%m%d")
    elif isinstance(export_date, date):
        stamp = export_date.strftime("%Y%m%d")
    else:
        stamp = datetime.now().strftime("%Y%m%d")
    return f"{slug}_{stamp}.{ext}"


def sanitize_csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet CSV formula injection on string cells only.

    Leaves numeric values (``int``, ``float``, ``Decimal``) untouched so
    legitimate negative numbers like ``-0.05`` are preserved cleanly.
    """
    if not isinstance(value, str):
        return value
    if not value:
        return value
    stripped = value.lstrip(" ")
    if value.startswith(_FORMULA_PREFIXES) or stripped.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def sanitize_dataframe_for_csv(df: pd.DataFrame | None) -> pd.DataFrame:
    """Return a copy of ``df`` with string cells neutralized against formula injection."""
    if df is None:
        return pd.DataFrame()
    if df.empty:
        return df.copy()

    safe_df = df.copy()
    for col in safe_df.columns:
        series = safe_df[col]
        if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
            continue
        safe_df[col] = series.map(sanitize_csv_cell)
    return safe_df


def dataframe_to_csv_bytes(df: pd.DataFrame | None) -> bytes:
    """Serialize a DataFrame to UTF-8 CSV bytes safely, preserving headers on empty frames."""
    if df is None:
        return b""
    safe_df = sanitize_dataframe_for_csv(df)
    csv_text = safe_df.to_csv(index=False)
    return csv_text.encode("utf-8")


def _fmt_int(value: Any) -> str:
    if value is None or pd.isna(value):
        return "0"
    return f"{int(value):,}"


def _fmt_float(value: Any, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return f"{0.0:.{decimals}f}"
    return f"{float(value):.{decimals}f}"


def _escape_md_cell(value: Any) -> str:
    """Format a scalar value safely for a GitHub-Flavored Markdown table cell."""
    if value is None:
        return "N/A"
    try:
        if pd.isna(value):
            return "N/A"
    except (TypeError, ValueError):
        pass
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        text = f"{value:.2f}" if not value.is_integer() else f"{value:.1f}"
    else:
        text = str(value)
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _dataframe_to_markdown_table(
    df: pd.DataFrame | None,
    columns: Sequence[tuple[str, str]],
) -> str:
    """Render selected DataFrame columns as a clean Markdown table."""
    if df is None or df.empty:
        return "_No records available._"

    active_cols = [(col, label) for col, label in columns if col in df.columns]
    if not active_cols:
        active_cols = [(str(col), str(col)) for col in df.columns]

    headers = " | ".join(label for _, label in active_cols)
    separators = " | ".join("---" for _ in active_cols)
    lines = [f"| {headers} |", f"| {separators} |"]

    for _, row in df.iterrows():
        cells = " | ".join(_escape_md_cell(row[col]) for col, _ in active_cols)
        lines.append(f"| {cells} |")
    return "\n".join(lines)


def build_executive_summary_markdown(
    kpi_summary: Mapping[str, Any] | None,
    attrition_df: pd.DataFrame | None,
    bottlenecks_df: pd.DataFrame | None,
    *,
    mode_label: str,
    generated_at: datetime | None = None,
) -> str:
    """Build a compact, print-ready Markdown Executive Summary Report."""
    ts = generated_at or datetime.now(timezone.utc)
    ts_str = ts.strftime("%Y-%m-%d %H:%M:%S UTC") if ts.tzinfo else ts.strftime("%Y-%m-%d %H:%M:%S")
    kpi = dict(kpi_summary or {})

    attrition_cols: tuple[tuple[str, str], ...] = (
        ("department_name", "Department"),
        ("headcount", "Headcount"),
        ("attrition_count", "Attrition Count"),
        ("attrition_rate", "Attrition Rate (%)"),
        ("overtime_pct", "Overtime (%)"),
        ("avg_satisfaction", "Avg Job Sat."),
        ("avg_work_life_balance", "Avg WLB"),
        ("avg_environment_satisfaction", "Avg Env. Sat."),
    )
    bottleneck_cols: tuple[tuple[str, str], ...] = (
        ("project_id", "ID"),
        ("project_name", "Project"),
        ("status", "Status"),
        ("assigned_count", "Assigned"),
        ("avg_allocation_pct", "Avg Alloc (%)"),
        ("review_count", "Reviews"),
        ("review_coverage_pct", "Coverage (%)"),
        ("bottleneck_indicator", "Indicator"),
    )

    attrition_table = _dataframe_to_markdown_table(attrition_df, attrition_cols)
    bottlenecks_table = _dataframe_to_markdown_table(bottlenecks_df, bottleneck_cols)

    flagged_projects = 0
    total_projects = 0
    if bottlenecks_df is not None and not bottlenecks_df.empty:
        total_projects = len(bottlenecks_df)
        if "bottleneck_indicator" in bottlenecks_df.columns:
            flagged_projects = int(
                (bottlenecks_df["bottleneck_indicator"].astype(str) != "Normal").sum()
            )

    sections = [
        "# Executive Workforce Analytics Summary",
        "",
        f"- **Runtime Mode:** {mode_label}",
        f"- **Generated At:** {ts_str}",
        "- **Data Source:** Cached Star Schema Analytics (`employee_dwh` views / active session)",
        "",
        "## 1. Workforce & Review KPI Overview",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Total Employees | {_fmt_int(kpi.get('total_employees'))} |",
        f"| Total Performance Reviews | {_fmt_int(kpi.get('total_reviews'))} |",
        f"| Overall Average Rating | {_fmt_float(kpi.get('avg_rating'), 2)} / 5.00 |",
        f"| Observed Attrition Count | {_fmt_int(kpi.get('attrition_count'))} |",
        f"| Observed Attrition Rate | {_fmt_float(kpi.get('attrition_rate'), 2)}% |",
        f"| Active Projects | {_fmt_int(kpi.get('active_projects'))} |",
        "",
        "## 2. Observed Department Attrition & Satisfaction",
        "",
        "> **Descriptive Snapshot Note:** Attrition metrics reflect observed source-snapshot "
        "outcomes (`Dim_Employee.is_current = 1`) paired with review satisfaction scores, not a "
        "predictive model of future attrition.",
        "",
        attrition_table,
        "",
        "## 3. Project Bottlenecks Overview",
        "",
        f"Tracked projects: **{total_projects}** | Non-normal / flagged indicators: **{flagged_projects}**",
        "",
        bottlenecks_table,
        "",
    ]
    return "\n".join(sections)


def executive_summary_to_bytes(
    kpi_summary: Mapping[str, Any] | None,
    attrition_df: pd.DataFrame | None,
    bottlenecks_df: pd.DataFrame | None,
    *,
    mode_label: str,
    generated_at: datetime | None = None,
) -> bytes:
    """Return UTF-8 encoded bytes for the Executive Summary Markdown report."""
    report = build_executive_summary_markdown(
        kpi_summary=kpi_summary,
        attrition_df=attrition_df,
        bottlenecks_df=bottlenecks_df,
        mode_label=mode_label,
        generated_at=generated_at,
    )
    return report.encode("utf-8")
