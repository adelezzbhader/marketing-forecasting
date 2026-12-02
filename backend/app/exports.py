"""Exports: forecast CSV/Excel, metrics, validation results and a dashboard report."""

from __future__ import annotations

import io
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import pandas as pd

from .utils import to_jsonable


EXPORT_KINDS = {
    "forecast_csv": ("forecast.csv", "text/csv"),
    "forecast_excel": ("forecast.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "metrics_csv": ("model_metrics.csv", "text/csv"),
    "validation_csv": ("validation_results.csv", "text/csv"),
    "report_md": ("forecasting_report.md", "text/markdown; charset=utf-8"),
    "report_pdf": ("forecast_report.pdf", "application/pdf"),
}

# Dashboard palette (kept in sync with the web app).
NAVY = "#0F172A"
NAVY_SOFT = "#1E293B"
BLUE = "#2563EB"
BLUE_SOFT = "#EFF6FF"
ORANGE = "#D97706"
ORANGE_SOFT = "#FFF7ED"
GREEN = "#059669"
GREEN_SOFT = "#ECFDF5"
RED = "#DC2626"
RED_SOFT = "#FEF2F2"
SLATE = "#64748B"
SLATE_SOFT = "#F1F5F9"
BORDER = "#E2E8F0"
TEXT = "#0F172A"
TEXT_SOFT = "#475569"


def _forecast_frame(result: dict[str, Any]) -> pd.DataFrame:
    rows = result.get("forecast", {}).get("forecast", [])
    frame = pd.DataFrame(rows)
    if frame.empty:
        return pd.DataFrame(columns=["period", "predicted", "lower_80", "upper_80", "lower_95", "upper_95"])
    out = pd.DataFrame(
        {
            "period": frame["period_label"],
            "date": frame["date"],
            "predicted": frame["predicted"],
            "lower_80": frame["lower80"],
            "upper_80": frame["upper80"],
            "lower_95": frame["lower95"],
            "upper_95": frame["upper95"],
        }
    )
    return out


def _metrics_frame(result: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for model in result.get("models", []):
        metrics = model.get("metrics") or {}
        train = model.get("train_metrics") or {}
        rows.append(
            {
                "model": model.get("label"),
                "model_key": model.get("key"),
                "family": model.get("family"),
                "status": model.get("status"),
                "selected": bool(model.get("selected")),
                "validation_mae": metrics.get("mae"),
                "validation_rmse": metrics.get("rmse"),
                "validation_wape": metrics.get("wape"),
                "validation_mape": metrics.get("mape"),
                "validation_mase": metrics.get("mase"),
                "validation_observations": metrics.get("observations"),
                "train_mae": train.get("mae"),
                "train_rmse": train.get("rmse"),
                "train_wape": train.get("wape"),
                "train_mape": train.get("mape"),
                "notes": model.get("reason") or "; ".join(model.get("notes") or []),
            }
        )
    index_cols = ["model", "model_key", "family", "status", "selected"]
    metric_cols = [c for c in rows[0].keys() if c not in index_cols and c != "notes"] if rows else []
    frame = pd.DataFrame(rows)
    if not frame.empty:
        frame = frame[index_cols + metric_cols + ["notes"]]
    return frame


def _validation_frame(result: dict[str, Any]) -> pd.DataFrame:
    validation = result.get("validation", {})
    dates = validation.get("dates", [])
    actual = validation.get("actual", [])
    predictions = validation.get("predictions", {})
    labels = {m.get("key"): m.get("label") for m in result.get("models", [])}
    data: dict[str, Any] = {"period": dates, "actual": actual}
    for key, values in predictions.items():
        data[labels.get(key, key)] = values
    frame = pd.DataFrame(data)
    if frame.empty:
        return pd.DataFrame(columns=["period", "actual"])
    return frame


def _report_text(result: dict[str, Any]) -> str:
    config = result.get("config", {})
    best = result.get("best_model", {})
    metrics = best.get("metrics") or {}
    summary = result.get("series_summary", {})
    context = result.get("job_context", {})
    split = result.get("split", {})
    reliability = result.get("reliability", {})
    lines: list[str] = []
    lines.append("# Marketing Forecasting Report")
    lines.append("")
    lines.append(f"Generated: {result.get('generated_at', '')}")
    lines.append(f"Session: `{context.get('session_id', '')}`")
    lines.append("")
    lines.append("## Configuration")
    lines.append("")
    lines.append(f"- Target: **{result.get('target_label', config.get('target'))}**")
    lines.append(f"- Frequency: **{result.get('frequency_label', config.get('frequency'))}**")
    lines.append(f"- Horizon: **{result.get('horizon')} periods**")
    lines.append(f"- Refund treatment: `{config.get('refund_treatment')}`")
    lines.append(f"- Missing-period policy: `{config.get('missing_policy')}`")
    filters = context.get("preprocessing", {}).get("filters") or {}
    filter_text = ", ".join(f"{k}={v.get('value')}" for k, v in filters.items()) if filters else "none"
    lines.append(f"- Filters: {filter_text}")
    lines.append("")
    lines.append("## Data used")
    lines.append("")
    lines.append(f"- Periods in series: {summary.get('periods')} ({summary.get('start')} to {summary.get('end')})")
    lines.append(f"- Observed periods: {summary.get('observed_periods')}; missing periods: {summary.get('missing_periods')}; imputed: {summary.get('imputed_periods')}")
    lines.append(f"- Transactions used: {summary.get('row_count_used')}; refund rows: {summary.get('refund_rows')}")
    lines.append(f"- Outliers flagged (kept): {summary.get('outlier_count')}")
    lines.append("")
    lines.append("## Evaluation")
    lines.append("")
    lines.append(f"- Split method: {split.get('method')}")
    lines.append(f"- Train / validation / test periods: {split.get('train_len')} / {split.get('val_len')} / {split.get('test_len')}")
    lines.append("- Random splitting was **not** used.")
    lines.append("")
    if best:
        lines.append(f"### Selected model: {best.get('label')}")
        lines.append("")
        lines.append(best.get("reason", ""))
        lines.append("")
    lines.append("| Metric | Value |")
    lines.append("| --- | --- |")
    for key in ("mae", "rmse", "wape", "mape", "mase", "observations"):
        value = metrics.get(key)
        if key == "wape" and value is not None:
            value = f"{value:.4f} ({value:.1%})"
        elif key == "mape" and value is not None:
            value = f"{value:.2f}%"
        lines.append(f"| {key.upper()} | {value if value is not None else 'not available'} |")
    lines.append("")
    if result.get("test_metrics"):
        tm = result["test_metrics"]
        lines.append(
            f"Untouched final holdout: MAE {tm.get('mae')}, RMSE {tm.get('rmse')}, "
            f"WAPE {tm.get('wape')}, MAPE {tm.get('mape')}."
        )
        lines.append("")
    cv = result.get("cross_validation", {})
    if cv.get("folds"):
        lines.append("### Rolling-origin cross-validation")
        lines.append("")
        lines.append("| Fold | Train periods | Test periods | WAPE | MAE |")
        lines.append("| --- | --- | --- | --- | --- |")
        for fold in cv["folds"]:
            m = fold.get("metrics") or {}
            lines.append(
                f"| {fold.get('fold')} | {fold.get('train_periods')} | {fold.get('test_periods')} | "
                f"{m.get('wape')} | {m.get('mae')} |"
            )
        lines.append("")
    lines.append("## Forecast")
    lines.append("")
    lines.append(f"- Total predicted over horizon: {result.get('forecast', {}).get('total_predicted')}")
    lines.append(f"- Average predicted per period: {result.get('forecast', {}).get('average_per_period')}")
    lines.append(f"- Interval source: {result.get('forecast', {}).get('interval_source')}")
    lines.append("")
    forecast_rows = result.get("forecast", {}).get("forecast", [])
    if forecast_rows:
        lines.append("| Period | Predicted | Lower 80% | Upper 80% | Lower 95% | Upper 95% |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for row in forecast_rows[:60]:
            lines.append(
                f"| {row.get('period_label')} | {row.get('predicted')} | {row.get('lower80')} | "
                f"{row.get('upper80')} | {row.get('lower95')} | {row.get('upper95')} |"
            )
        if len(forecast_rows) > 60:
            lines.append("")
            lines.append(f"*Showing the first 60 of {len(forecast_rows)} forecast periods. Download the CSV/Excel for the complete table.*")
        lines.append("")
    lines.append("## Reliability")
    lines.append("")
    lines.append(f"- Level: **{reliability.get('level', 'unknown')}** (score {reliability.get('score', 'n/a')}/100)")
    lines.append(f"- {reliability.get('summary', '')}")
    for reason in reliability.get("reasons", []):
        lines.append(f"- {reason}")
    lines.append("")
    lines.append("## Warnings and limitations")
    lines.append("")
    for warning in result.get("warnings", []):
        lines.append(f"- **{warning.get('severity', 'info').title()}**: {warning.get('message')} {warning.get('recommendation', '')}")
    for limitation in result.get("limitations", []):
        lines.append(f"- {limitation}")
    lines.append("")
    lines.append("## Preprocessing notes")
    lines.append("")
    for note in context.get("preprocessing", {}).get("notes", []):
        lines.append(f"- {note}")
    lines.append("")
    lines.append("## Explainability")
    lines.append("")
    for driver in result.get("explainability", {}).get("drivers", []):
        lines.append(f"- {driver}")
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    for caveat in result.get("explainability", {}).get("caveats", []):
        lines.append(f"- {caveat}")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(
        "Actual historical observations, model-generated forecasts and estimated prediction intervals are distinct. "
        "Prediction intervals are not guaranteed minimum/maximum values. This report contains no customer-level records."
    )
    return "\n".join(lines)


def _fmt_money(value: Any) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if pd.isna(num):
        return "n/a"
    return f"${num:,.0f}"


def _fmt_compact_money(value: Any) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if pd.isna(num):
        return "n/a"
    for threshold, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if abs(num) >= threshold:
            return f"${num / threshold:,.1f}{suffix}"
    return f"${num:,.0f}"


def _fmt_pct(value: Any, digits: int = 1) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if pd.isna(num):
        return "n/a"
    # wape is always a fraction in this project (0.133 -> 13.3%)
    return f"{num * 100:.{digits}f}%"


def _fmt_signed_pct(value: Any, digits: int = 1) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "n/a"
    if pd.isna(num):
        return "n/a"
    return f"{num * 100:+.{digits}f}%"


def _business_summary(result: dict[str, Any]) -> dict[str, Any]:
    """Return the business story, with a safe fallback for older result payloads."""
    story = result.get("business_summary") or {}
    best = result.get("best_model", {}) or {}
    metrics = best.get("metrics") or {}
    forecast = result.get("forecast", {}) or {}
    rows = forecast.get("forecast", []) or []
    reliability = result.get("reliability", {}) or {}
    horizon = result.get("horizon") or len(rows)
    total = forecast.get("total_predicted")
    average = forecast.get("average_per_period")

    if story:
        return {
            "headline": story.get("headline") or "Forecast summary",
            "summary": story.get("summary") or "",
            "highlights": story.get("highlights") or [],
            "watchouts": story.get("watchouts") or [],
            "recommendations": story.get("recommendations") or [],
        }

    highlights = [
        {"title": "Expected total", "value": _fmt_money(total), "detail": f"next {horizon} periods", "tone": "accent"},
        {"title": "Average per period", "value": _fmt_money(average), "detail": "expected revenue", "tone": "neutral"},
        {
            "title": "Best model",
            "value": best.get("label", "Selected model"),
            "detail": f"validation error {_fmt_pct(metrics.get('wape'))}",
            "tone": "accent",
        },
        {
            "title": "Forecast confidence",
            "value": str(reliability.get("level", "unknown")).title(),
            "detail": "based on past accuracy and data quality",
            "tone": "success" if reliability.get("level") == "high" else "warning" if reliability.get("level") == "medium" else "danger",
        },
    ]
    return {
        "headline": f"Expected revenue over the next {horizon} periods is {_fmt_money(total)}.",
        "summary": (
            f"The selected model is {best.get('label', 'the best of the trained models')}, with a validation "
            f"error of {_fmt_pct(metrics.get('wape'))}. The average expected revenue is {_fmt_money(average)} per period."
        ),
        "highlights": highlights,
        "watchouts": [
            "Forecasts are estimates based on past patterns and will not match actual revenue exactly.",
            "Prediction intervals show uncertainty, not guaranteed minimum or maximum values.",
        ],
        "recommendations": [
            f"Plan for about {_fmt_money(total)} over the next {horizon} periods.",
            "Re-run the forecast every month as new sales arrive.",
        ],
    }


def _history_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    return result.get("forecast", {}).get("historical", []) or []


def _monthly_history(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows = _history_rows(result)
    if not rows:
        return []
    frame = pd.DataFrame(rows)
    if "date" not in frame.columns or "actual" not in frame.columns:
        return []
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["actual"] = pd.to_numeric(frame["actual"], errors="coerce")
    frame = frame.dropna(subset=["date", "actual"])
    if frame.empty:
        return []
    monthly = (
        frame.assign(period=frame["date"].dt.to_period("M").astype(str))
        .groupby("period", as_index=False)["actual"]
        .sum()
        .tail(12)
    )
    return monthly.to_dict(orient="records")


# ---------------------------------------------------------------------------
# Chart images for the PDF
# ---------------------------------------------------------------------------


def _chart_style(ax) -> None:  # type: ignore[no-untyped-def]
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(BORDER)
    ax.spines["bottom"].set_color(BORDER)
    ax.tick_params(colors=SLATE, labelsize=8)
    ax.grid(axis="y", color=BORDER, linewidth=0.8, alpha=0.9)
    ax.set_axisbelow(True)


def _forecast_chart_png(result: dict[str, Any]) -> bytes | None:
    rows = _history_rows(result)
    forecast = result.get("forecast", {}).get("forecast", []) or []
    if not rows and not forecast:
        return None
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import FuncFormatter

        history = rows[-90:]
        labels = [str(row.get("period_label") or row.get("date") or "") for row in history]
        labels += [str(row.get("period_label") or row.get("date") or "") for row in forecast]
        x_hist = list(range(len(history)))
        x_fore = list(range(len(history), len(history) + len(forecast)))

        fig, ax = plt.subplots(figsize=(9.4, 3.2), dpi=170)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")

        if history:
            actual = [float(row.get("actual") or 0) for row in history]
            ax.plot(x_hist, actual, color=BLUE, linewidth=1.8, label="Actual revenue")
        if forecast:
            predicted = [float(row.get("predicted") or 0) for row in forecast]
            lower = [float(row.get("lower80") or 0) for row in forecast]
            upper = [float(row.get("upper80") or 0) for row in forecast]
            ax.fill_between(x_fore, lower, upper, color=ORANGE, alpha=0.18, linewidth=0, label="80% range")
            ax.plot(x_fore, predicted, color=ORANGE, linewidth=2.1, linestyle=(0, (5, 3)), label="Forecast")
            if history:
                ax.axvline(len(history) - 0.5, color=SLATE, linewidth=1, linestyle=":", alpha=0.8)
                ax.text(
                    len(history) - 0.4,
                    ax.get_ylim()[1],
                    " forecast starts",
                    color=SLATE,
                    fontsize=7,
                    va="top",
                )

        _chart_style(ax)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: _fmt_compact_money(value)))
        step = max(1, len(labels) // 8)
        ax.set_xticks(list(range(0, len(labels), step)))
        ax.set_xticklabels([labels[i] for i in range(0, len(labels), step)], rotation=0)
        ax.legend(loc="upper left", frameon=False, fontsize=7.5, ncol=3)
        fig.tight_layout(pad=0.6)
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", facecolor="white")
        plt.close(fig)
        return buffer.getvalue()
    except Exception:
        return None


def _monthly_chart_png(monthly: list[dict[str, Any]]) -> bytes | None:
    if not monthly:
        return None
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import FuncFormatter

        labels = [str(row["period"]) for row in monthly]
        values = [float(row["actual"]) for row in monthly]
        fig, ax = plt.subplots(figsize=(9.4, 2.5), dpi=170)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        bars = ax.bar(range(len(values)), values, color=BLUE, width=0.68)
        if bars:
            bars[-1].set_color(ORANGE)
        _chart_style(ax)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: _fmt_compact_money(value)))
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=0, fontsize=7.5)
        fig.tight_layout(pad=0.6)
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", facecolor="white")
        plt.close(fig)
        return buffer.getvalue()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# PDF dashboard
# ---------------------------------------------------------------------------


def _build_pdf(result: dict[str, Any]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Image,
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    info = _business_summary(result)
    best = result.get("best_model", {}) or {}
    metrics = best.get("metrics") or {}
    forecast = result.get("forecast", {}) or {}
    reliability = result.get("reliability", {}) or {}
    series = result.get("series_summary", {}) or {}
    horizon = result.get("horizon") or 0
    target = result.get("target_label") or result.get("target") or "Revenue"
    frequency = result.get("frequency_label") or ""
    total = forecast.get("total_predicted")
    average = forecast.get("average_per_period")

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title="Revenue Forecast Dashboard",
        author="Forecast Studio",
    )
    styles = getSampleStyleSheet()

    def safe(value: Any) -> str:
        return xml_escape(str(value if value is not None else ""))

    title_style = ParagraphStyle(
        "DashTitle", parent=styles["Title"], fontSize=21, leading=24, textColor=colors.white
    )
    subtitle_style = ParagraphStyle(
        "DashSub", parent=styles["Normal"], fontSize=9, leading=12, textColor=colors.HexColor("#CBD5E1")
    )
    section = ParagraphStyle(
        "Section", parent=styles["Heading2"], fontSize=12, leading=15,
        spaceBefore=10, spaceAfter=5, textColor=colors.HexColor(NAVY),
    )
    body = ParagraphStyle(
        "Body", parent=styles["Normal"], fontSize=9.3, leading=13, textColor=colors.HexColor(TEXT_SOFT)
    )
    small = ParagraphStyle(
        "Small", parent=styles["Normal"], fontSize=8, leading=10.5, textColor=colors.HexColor(SLATE)
    )
    label_style = ParagraphStyle(
        "KpiLabel", parent=styles["Normal"], fontSize=7.4, leading=9,
        textColor=colors.HexColor(SLATE), spaceAfter=3,
    )
    value_style = ParagraphStyle(
        "KpiValue", parent=styles["Normal"], fontSize=14.5, leading=17,
        textColor=colors.HexColor(NAVY), fontName="Helvetica-Bold",
    )
    detail_style = ParagraphStyle(
        "KpiDetail", parent=styles["Normal"], fontSize=7.2, leading=9,
        textColor=colors.HexColor(SLATE),
    )
    card_title = ParagraphStyle(
        "CardTitle", parent=styles["Normal"], fontSize=9.5, leading=12,
        textColor=colors.HexColor(NAVY), fontName="Helvetica-Bold", spaceAfter=4,
    )

    story: list[Any] = []

    # ---- header band -----------------------------------------------------
    header = Table(
        [
            [
                [
                    Paragraph("Revenue Forecast Dashboard", title_style),
                    Paragraph(
                        f"{safe(target)} · {safe(frequency)} · next {horizon} periods · generated {safe(result.get('generated_at', ''))}",
                        subtitle_style,
                    ),
                ]
            ]
        ],
        colWidths=[doc.width],
    )
    header.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(NAVY)),
                ("LEFTPADDING", (0, 0), (-1, -1), 14),
                ("RIGHTPADDING", (0, 0), (-1, -1), 14),
                ("TOPPADDING", (0, 0), (-1, -1), 12),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    story.append(header)
    story.append(Spacer(1, 9))

    # ---- KPI cards -------------------------------------------------------
    kpis = [
        ("EXPECTED TOTAL", _fmt_money(total), f"over the next {horizon} periods", BLUE_SOFT, BLUE),
        ("AVERAGE / PERIOD", _fmt_money(average), f"{frequency.lower() or 'period'} forecast", SLATE_SOFT, NAVY_SOFT),
        ("BEST MODEL", str(best.get("label") or "Selected model"), f"validation error {_fmt_pct(metrics.get('wape'))}", ORANGE_SOFT, ORANGE),
        (
            "FORECAST CONFIDENCE",
            str(reliability.get("level") or "unknown").title(),
            f"score {reliability.get('score', 'n/a')}/100",
            GREEN_SOFT if reliability.get("level") == "high" else RED_SOFT if reliability.get("level") == "low" else ORANGE_SOFT,
            GREEN if reliability.get("level") == "high" else RED if reliability.get("level") == "low" else ORANGE,
        ),
    ]
    kpi_data = [
        [
            [
                Paragraph(title, label_style),
                Paragraph(
                    safe(value),
                    ParagraphStyle(
                        "KpiValueLong",
                        parent=value_style,
                        fontSize=10.5 if len(str(value)) > 16 else value_style.fontSize,
                        leading=13 if len(str(value)) > 16 else value_style.leading,
                    )
                    if len(str(value)) > 16
                    else value_style,
                ),
                Paragraph(safe(detail), detail_style),
            ]
            for title, value, detail, _bg, _fg in kpis
        ]
    ]
    kpi_table = Table(kpi_data, colWidths=[doc.width / 4.0] * 4)
    kpi_style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(BORDER)),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.white),
    ]
    for index, (_title, _value, _detail, bg, fg) in enumerate(kpis):
        kpi_style.append(("BACKGROUND", (index, 0), (index, 0), colors.HexColor(bg)))
        kpi_style.append(("LINEBEFORE", (index, 0), (index, 0), 3, colors.HexColor(fg)))
    kpi_table.setStyle(TableStyle(kpi_style))
    story.append(kpi_table)
    story.append(Spacer(1, 8))

    # ---- business story --------------------------------------------------
    summary_cell = [
        Paragraph(safe(info["headline"]), ParagraphStyle(
            "StoryHead", parent=styles["Normal"], fontSize=11, leading=14,
            textColor=colors.HexColor(NAVY), fontName="Helvetica-Bold", spaceAfter=4,
        )),
        Paragraph(safe(info["summary"]), body),
    ]
    summary_table = Table([[summary_cell]], colWidths=[doc.width])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(BLUE_SOFT)),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#BFDBFE")),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 8))

    # ---- forecast chart --------------------------------------------------
    chart = _forecast_chart_png(result)
    if chart:
        story.append(Paragraph("Revenue history and forecast", section))
        story.append(Image(io.BytesIO(chart), width=doc.width, height=doc.width * 3.2 / 9.4))
        story.append(Spacer(1, 4))

    # ---- highlights, watchouts, actions ---------------------------------
    def bullet_block(title: str, items: list[str], color: str, bg: str) -> list[Any]:
        content: list[Any] = [Paragraph(safe(title), ParagraphStyle(
            "BlockTitle", parent=styles["Normal"], fontSize=9.5, leading=12,
            textColor=colors.HexColor(color), fontName="Helvetica-Bold", spaceAfter=4,
        ))]
        for item in items[:4]:
            content.append(Paragraph(f"• {safe(item)}", small))
        table = Table([[content]], colWidths=[(doc.width - 12) / 3.0])
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return [table]

    highlight_items = [
        f"{item.get('title')}: {item.get('value')} — {item.get('detail')}"
        for item in (info.get("highlights") or [])
        if item.get("title")
    ]
    blocks = [
        bullet_block("Highlights", highlight_items, GREEN, GREEN_SOFT),
        bullet_block("Watch out for", info.get("watchouts") or [], ORANGE, ORANGE_SOFT),
        bullet_block("Recommended actions", info.get("recommendations") or [], BLUE, BLUE_SOFT),
    ]
    block_table = Table([blocks], colWidths=[doc.width / 3.0] * 3)
    block_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(Spacer(1, 4))
    story.append(block_table)

    # ---- page 2: monthly chart, forecast table, model comparison --------
    story.append(PageBreak())
    story.append(Paragraph("Monthly revenue trend", section))
    monthly = _monthly_history(result)
    monthly_png = _monthly_chart_png(monthly)
    if monthly_png:
        story.append(Image(io.BytesIO(monthly_png), width=doc.width, height=doc.width * 2.5 / 9.4))
    else:
        story.append(Paragraph("Not enough history to draw a monthly chart.", small))
    story.append(Spacer(1, 6))

    forecast_rows = forecast.get("forecast", []) or []
    if forecast_rows:
        story.append(Paragraph("Forecast detail", section))
        table_data = [["Period", "Forecast", "80% low", "80% high", "95% low", "95% high"]]
        for row in forecast_rows[:14]:
            table_data.append(
                [
                    str(row.get("period_label", row.get("date", ""))),
                    _fmt_money(row.get("predicted")),
                    _fmt_money(row.get("lower80")),
                    _fmt_money(row.get("upper80")),
                    _fmt_money(row.get("lower95")),
                    _fmt_money(row.get("upper95")),
                ]
            )
        ft = Table(table_data, colWidths=[doc.width / 6.0] * 6)
        ft.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.2),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(BORDER)),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ]
            )
        )
        story.append(ft)
        if len(forecast_rows) > 14:
            story.append(Spacer(1, 3))
            story.append(Paragraph("The full forecast table is included in the Excel export.", small))
        story.append(Spacer(1, 8))

    models = [m for m in (result.get("models") or []) if m.get("status") == "ok"]
    models.sort(key=lambda m: ((m.get("metrics") or {}).get("wape") is None, (m.get("metrics") or {}).get("wape") or 0))
    if models:
        story.append(Paragraph("How the models compared", section))
        comparison = [["Model", "Family", "Validation WAPE", "MAE", "Selected"]]
        for model in models[:6]:
            model_metrics = model.get("metrics") or {}
            comparison.append(
                [
                    str(model.get("label") or model.get("key")),
                    str(model.get("family") or ""),
                    _fmt_pct(model_metrics.get("wape")),
                    _fmt_money(model_metrics.get("mae")),
                    "Yes" if model.get("selected") else "",
                ]
            )
        mt = Table(comparison, colWidths=[doc.width * 0.36, doc.width * 0.2, doc.width * 0.18, doc.width * 0.16, doc.width * 0.1])
        mt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(SLATE_SOFT)),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor(NAVY)),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.2),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(BORDER)),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("ALIGN", (2, 1), (3, -1), "RIGHT"),
                ]
            )
        )
        story.append(mt)

    story.append(Spacer(1, 10))
    story.append(Paragraph("Notes", section))
    caveats = [
        "Actual historical values, model forecasts and prediction intervals are distinct and shown separately.",
        "Prediction intervals are estimates of uncertainty, not guaranteed minimum or maximum values.",
        "The model was selected on a chronological validation window; future performance may differ.",
        "This report contains no customer-level records.",
    ]
    for item in caveats:
        story.append(Paragraph(f"• {safe(item)}", small))

    def footer(canvas, doc_obj):  # type: ignore[no-untyped-def]
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor(BORDER))
        canvas.setLineWidth(0.6)
        canvas.line(doc_obj.leftMargin, 9 * mm, A4[0] - doc_obj.rightMargin, 9 * mm)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor(SLATE))
        canvas.drawString(doc_obj.leftMargin, 5.5 * mm, "Forecast Studio · Revenue forecast dashboard")
        canvas.drawRightString(A4[0] - doc_obj.rightMargin, 5.5 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Excel dashboard
# ---------------------------------------------------------------------------


def _build_excel(result: dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    buffer = io.BytesIO()
    forecast = _forecast_frame(result)
    metrics = _metrics_frame(result)
    validation = _validation_frame(result)
    history = pd.DataFrame(_history_rows(result))
    if not history.empty:
        keep = [c for c in ["period_label", "date", "actual", "observed", "imputed", "is_outlier"] if c in history.columns]
        history = history[keep]
        history.columns = ["period", "date", "actual", "observed", "imputed", "outlier"][: len(keep)]
    report_lines = _report_text(result).splitlines()
    report_df = pd.DataFrame({"report": report_lines})

    # Chart data: aligned history + forecast.
    hist_rows = _history_rows(result)[-60:]
    forecast_rows = result.get("forecast", {}).get("forecast", []) or []
    chart_rows: list[dict[str, Any]] = []
    for row in hist_rows:
        chart_rows.append(
            {
                "period": row.get("period_label") or row.get("date"),
                "actual": row.get("actual"),
                "forecast": None,
                "lower_80": None,
                "upper_80": None,
            }
        )
    for row in forecast_rows:
        chart_rows.append(
            {
                "period": row.get("period_label") or row.get("date"),
                "actual": None,
                "forecast": row.get("predicted"),
                "lower_80": row.get("lower80"),
                "upper_80": row.get("upper80"),
            }
        )
    chart_df = pd.DataFrame(chart_rows)
    monthly = pd.DataFrame(_monthly_history(result))

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        workbook: Workbook = writer.book
        dashboard = workbook.create_sheet("Dashboard", 0)
        forecast.to_excel(writer, sheet_name="Forecast", index=False)
        metrics.to_excel(writer, sheet_name="Model Metrics", index=False)
        validation.to_excel(writer, sheet_name="Validation", index=False)
        if not history.empty:
            history.to_excel(writer, sheet_name="History", index=False)
        report_df.to_excel(writer, sheet_name="Report", index=False)
        chart_df.to_excel(writer, sheet_name="Chart Data", index=False)
        if not monthly.empty:
            monthly.to_excel(writer, sheet_name="Chart Data", index=False, startcol=7)

        # Remove the empty default sheet, if present.
        if "Sheet" in workbook.sheetnames and workbook["Sheet"].max_row == 1:
            del workbook["Sheet"]

        # ---- shared styles -------------------------------------------------
        navy_fill = PatternFill("solid", fgColor=NAVY.replace("#", ""))
        white_font = Font(color="FFFFFF", bold=True)
        header_fill = PatternFill("solid", fgColor=NAVY.replace("#", ""))
        header_font = Font(color="FFFFFF", bold=True, size=10)
        thin = Side(style="thin", color=BORDER.replace("#", ""))
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        muted = Font(color=SLATE.replace("#", ""), size=9)

        def style_data_sheet(ws, title: str) -> None:
            ws.freeze_panes = "A2"
            ws.sheet_view.showGridLines = False
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(vertical="center", wrap_text=True)
            ws.row_dimensions[1].height = 24
            for column in range(1, ws.max_column + 1):
                letter = get_column_letter(column)
                width = 12
                for cell in ws[letter]:
                    if cell.value is not None:
                        width = max(width, min(42, len(str(cell.value)) + 3))
                ws.column_dimensions[letter].width = width
            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    cell.border = border
                    cell.alignment = Alignment(vertical="top", wrap_text=False)

        for name in ("Forecast", "Model Metrics", "Validation", "History"):
            if name in workbook.sheetnames:
                style_data_sheet(workbook[name], name)
        if "Report" in workbook.sheetnames:
            ws = workbook["Report"]
            ws.column_dimensions["A"].width = 130
            for cell in ws["A"]:
                cell.font = Font(name="Consolas", size=9, color=TEXT_SOFT.replace("#", ""))

        # ---- dashboard shell ----------------------------------------------
        ws = dashboard
        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = 90
        for column in range(1, 9):
            ws.column_dimensions[get_column_letter(column)].width = 15
        ws.merge_cells("A1:H1")
        ws["A1"] = "Revenue Forecast Dashboard"
        ws["A1"].font = Font(color="FFFFFF", bold=True, size=22)
        ws["A1"].fill = navy_fill
        ws["A1"].alignment = Alignment(vertical="center", horizontal="left", indent=1)
        ws.row_dimensions[1].height = 42

        ws.merge_cells("A2:H2")
        ws["A2"] = (
            f"{result.get('target_label', 'Revenue')} · {result.get('frequency_label', '')} · "
            f"next {result.get('horizon')} periods · generated {result.get('generated_at', '')}"
        )
        ws["A2"].font = Font(color="CBD5E1", size=9)
        ws["A2"].fill = navy_fill
        ws["A2"].alignment = Alignment(vertical="center", horizontal="left", indent=1)
        ws.row_dimensions[2].height = 20

        info = _business_summary(result)
        best = result.get("best_model", {}) or {}
        best_metrics = best.get("metrics") or {}
        reliability = result.get("reliability", {}) or {}
        forecast_info = result.get("forecast", {}) or {}

        kpis = [
            ("EXPECTED TOTAL", _fmt_money(forecast_info.get("total_predicted")), f"over the next {result.get('horizon')} periods", "EFF6FF", "2563EB"),
            ("AVERAGE / PERIOD", _fmt_money(forecast_info.get("average_per_period")), "expected revenue", "F1F5F9", "0F172A"),
            ("BEST MODEL", str(best.get("label") or "Selected model"), f"validation error {_fmt_pct(best_metrics.get('wape'))}", "FFF7ED", "D97706"),
            (
                "FORECAST CONFIDENCE",
                str(reliability.get("level") or "unknown").title(),
                f"score {reliability.get('score', 'n/a')}/100",
                "ECFDF5" if reliability.get("level") == "high" else "FEF2F2" if reliability.get("level") == "low" else "FFF7ED",
                "059669" if reliability.get("level") == "high" else "DC2626" if reliability.get("level") == "low" else "D97706",
            ),
        ]
        start_cols = [1, 3, 5, 7]
        for (label, value, detail, bg, fg), start_col in zip(kpis, start_cols):
            end_col = start_col + 1
            left = get_column_letter(start_col)
            right = get_column_letter(end_col)
            fill = PatternFill("solid", fgColor=bg)
            accent = Side(style="thick", color=fg)
            for row in range(4, 8):
                for col in range(start_col, end_col + 1):
                    cell = ws.cell(row=row, column=col)
                    cell.fill = fill
                    cell.border = Border(left=accent if col == start_col else thin, right=thin, top=thin, bottom=thin)
            ws.merge_cells(f"{left}4:{right}4")
            ws[f"{left}4"] = label
            ws[f"{left}4"].font = Font(color=SLATE.replace("#", ""), bold=True, size=8)
            ws[f"{left}4"].alignment = Alignment(vertical="center", indent=1)
            ws.merge_cells(f"{left}5:{right}6")
            ws[f"{left}5"] = value
            ws[f"{left}5"].font = Font(
                color=fg,
                bold=True,
                size=16 if len(str(value)) <= 18 else 11,
            )
            ws[f"{left}5"].alignment = Alignment(
                vertical="center", horizontal="left", indent=1, wrap_text=True
            )
            ws.merge_cells(f"{left}7:{right}7")
            ws[f"{left}7"] = detail
            ws[f"{left}7"].font = Font(color=SLATE.replace("#", ""), size=8)
            ws[f"{left}7"].alignment = Alignment(vertical="center", indent=1)

        ws.row_dimensions[4].height = 16
        ws.row_dimensions[5].height = 24
        ws.row_dimensions[6].height = 12
        ws.row_dimensions[7].height = 16

        # ---- story --------------------------------------------------------
        ws.merge_cells("A9:H9")
        ws["A9"] = info.get("headline") or "Forecast summary"
        ws["A9"].font = Font(color=NAVY.replace("#", ""), bold=True, size=13)
        ws["A9"].alignment = Alignment(vertical="center", indent=1)
        ws.merge_cells("A10:H12")
        ws["A10"] = info.get("summary") or ""
        ws["A10"].font = Font(color=TEXT_SOFT.replace("#", ""), size=10)
        ws["A10"].alignment = Alignment(vertical="top", wrap_text=True, indent=1)
        for row in range(10, 13):
            for col in range(1, 9):
                ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor="EFF6FF")

        blocks = [
            ("Highlights", [f"{i.get('title')}: {i.get('value')} — {i.get('detail')}" for i in (info.get("highlights") or [])], "059669"),
            ("Watch out for", info.get("watchouts") or [], "D97706"),
            ("Recommended actions", info.get("recommendations") or [], "2563EB"),
        ]
        block_cols = [1, 4, 7]
        for (title, items, color), start_col in zip(blocks, block_cols):
            end_col = start_col + 2
            ws.merge_cells(start_row=14, start_column=start_col, end_row=14, end_column=end_col)
            cell = ws.cell(row=14, column=start_col, value=title)
            cell.font = Font(color=color, bold=True, size=10)
            cell.alignment = Alignment(vertical="center", indent=1)
            for offset, item in enumerate(items[:4]):
                row = 15 + offset
                ws.merge_cells(start_row=row, start_column=start_col, end_row=row, end_column=end_col)
                cell = ws.cell(row=row, column=start_col, value=f"• {item}")
                cell.font = Font(color=TEXT_SOFT.replace("#", ""), size=9)
                cell.alignment = Alignment(vertical="top", wrap_text=True, indent=1)
                ws.row_dimensions[row].height = 28

        # ---- charts -------------------------------------------------------
        chart_sheet = workbook["Chart Data"]
        if not chart_df.empty:
            line = LineChart()
            line.title = "Revenue history and forecast"
            line.style = 2
            line.y_axis.title = "Revenue"
            line.x_axis.title = "Period"
            line.height = 8.2
            line.width = 18
            data = Reference(chart_sheet, min_col=2, max_col=3, min_row=1, max_row=len(chart_df) + 1)
            cats = Reference(chart_sheet, min_col=1, min_row=2, max_row=len(chart_df) + 1)
            line.add_data(data, titles_from_data=True)
            line.set_categories(cats)
            for series in line.series:
                series.smooth = False
            if len(line.series) >= 2:
                line.series[0].graphicalProperties.line.solidFill = "2563EB"
                line.series[0].graphicalProperties.line.width = 22000
                line.series[1].graphicalProperties.line.solidFill = "D97706"
                line.series[1].graphicalProperties.line.width = 26000
            ws.add_chart(line, "A22")

        if not monthly.empty:
            bar = BarChart()
            bar.title = "Monthly revenue"
            bar.style = 10
            bar.y_axis.title = "Revenue"
            bar.height = 7.4
            bar.width = 18
            data = Reference(chart_sheet, min_col=9, max_col=9, min_row=1, max_row=len(monthly) + 1)
            cats = Reference(chart_sheet, min_col=8, min_row=2, max_row=len(monthly) + 1)
            bar.add_data(data, titles_from_data=True)
            bar.set_categories(cats)
            if bar.series:
                bar.series[0].graphicalProperties.solidFill = "2563EB"
            ws.add_chart(bar, "A42")

        # ---- model comparison --------------------------------------------
        models = [m for m in (result.get("models") or []) if m.get("status") == "ok"]
        models.sort(key=lambda m: ((m.get("metrics") or {}).get("wape") is None, (m.get("metrics") or {}).get("wape") or 0))
        row = 62
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
        ws.cell(row=row, column=1, value="How the models compared").font = Font(color=NAVY.replace("#", ""), bold=True, size=11)
        row += 1
        headers = ["Model", "Family", "Validation WAPE", "MAE", "Selected"]
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=row, column=col, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.border = border
        for model in models[:6]:
            row += 1
            model_metrics = model.get("metrics") or {}
            values = [
                model.get("label") or model.get("key"),
                model.get("family") or "",
                _fmt_pct(model_metrics.get("wape")),
                _fmt_money(model_metrics.get("mae")),
                "Yes" if model.get("selected") else "",
            ]
            for col, value in enumerate(values, start=1):
                cell = ws.cell(row=row, column=col, value=value)
                cell.border = border
                cell.font = Font(size=9, bold=bool(model.get("selected") and col == 1))
                if model.get("selected"):
                    cell.fill = PatternFill("solid", fgColor="ECFDF5")

        # ---- footer -------------------------------------------------------
        row += 2
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
        ws.cell(
            row=row,
            column=1,
            value="Forecasts are estimates based on past patterns. Prediction intervals show uncertainty, not guaranteed minimum or maximum values.",
        ).font = muted

        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1

        # Chart Data sheet is supporting data only.
        chart_sheet.sheet_state = "hidden"

    return buffer.getvalue()


def build_export(result: dict[str, Any], kind: str) -> tuple[bytes, str, str]:
    if kind not in EXPORT_KINDS:
        raise KeyError("Unknown export type.")
    filename, media_type = EXPORT_KINDS[kind]
    if kind == "forecast_csv":
        data = _forecast_frame(result).to_csv(index=False).encode("utf-8-sig")
    elif kind == "metrics_csv":
        data = _metrics_frame(result).to_csv(index=False).encode("utf-8-sig")
    elif kind == "validation_csv":
        data = _validation_frame(result).to_csv(index=False).encode("utf-8-sig")
    elif kind == "report_md":
        data = _report_text(result).encode("utf-8")
    elif kind == "report_pdf":
        data = _build_pdf(result)
    else:
        data = _build_excel(result)
    return data, filename, media_type


def report_markdown(result: dict[str, Any]) -> str:
    return _report_text(result)
