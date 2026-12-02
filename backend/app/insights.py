"""Small, human-readable data overview used by the simplified insights page.

This module deliberately returns only a handful of numbers and short sentences:
total revenue, order value, coverage, a monthly trend, the leading segments and
a plain-language business story. It is descriptive only; no forecasting happens
here.

The ``headline``/``summary``/``highlights``/``watchouts``/``recommendations``
fields are written for a business owner, not a data scientist. They avoid
statistical jargon and always describe patterns as observations rather than
proof of cause and effect.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from .store import Session
from .utils import to_jsonable


def _safe_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if pd.notna(number) else None


def _money(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"${value:,.0f}"


def _pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}%}"


def _period_words(frequency_label: str) -> tuple[str, str]:
    """Return the singular/plural noun for a frequency ("Daily" -> day/days)."""
    label = (frequency_label or "").strip().lower()
    if label.startswith("day") or label in {"d", "daily"}:
        return "day", "days"
    if label.startswith("week") or label in {"w", "weekly"}:
        return "week", "weeks"
    if label.startswith("month") or label in {"m", "monthly"}:
        return "month", "months"
    return "period", "periods"


def _top_table(
    frame: pd.DataFrame,
    column: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    grouped = (
        frame.groupby(column, dropna=True)
        .agg(revenue=("gross_revenue", "sum"), transactions=("gross_revenue", "size"))
        .sort_values("revenue", ascending=False)
        .head(limit)
    )
    total = float(frame["gross_revenue"].sum()) or 0.0
    rows: list[dict[str, Any]] = []
    for name, row in grouped.iterrows():
        revenue = float(row["revenue"])
        rows.append(
            {
                "name": str(name),
                "revenue": revenue,
                "transactions": int(row["transactions"]),
                "share": (revenue / total) if total > 0 else None,
            }
        )
    return rows


def _monthly_momentum(monthly: list[dict[str, Any]]) -> float | None:
    """Average of the last three months versus the three before that."""
    if len(monthly) < 6:
        return None
    recent = sum(row["revenue"] for row in monthly[-3:]) / 3
    previous = sum(row["revenue"] for row in monthly[-6:-3]) / 3
    if previous <= 0:
        return None
    return (recent - previous) / previous


def _weekday_strength(sales: pd.DataFrame) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if len(sales) < 14 or "timestamp" not in sales.columns:
        return None, None
    try:
        grouped = (
            sales.assign(_weekday=sales["timestamp"].dt.day_name())
            .groupby("_weekday")["gross_revenue"]
            .mean()
            .sort_values(ascending=False)
        )
        if len(grouped) < 2:
            return None, None
        overall = float(grouped.mean())
        strongest = {
            "name": str(grouped.index[0]),
            "average": float(grouped.iloc[0]),
            "vs_average": ((float(grouped.iloc[0]) - overall) / overall) if overall > 0 else None,
        }
        weakest = {
            "name": str(grouped.index[-1]),
            "average": float(grouped.iloc[-1]),
            "vs_average": ((float(grouped.iloc[-1]) - overall) / overall) if overall > 0 else None,
        }
        return strongest, weakest
    except Exception:
        return None, None


def _build_data_story(
    *,
    revenue: float,
    order_count: int,
    days: int,
    start: pd.Timestamp,
    end: pd.Timestamp,
    avg_order_value: float | None,
    growth_pct: float | None,
    monthly_momentum: float | None,
    strongest_month: dict[str, Any] | None,
    categories: list[dict[str, Any]],
    channels: list[dict[str, Any]],
    top_products: list[dict[str, Any]],
    strongest_day: dict[str, Any] | None,
    weakest_day: dict[str, Any] | None,
    coverage: float | None,
    active_days: int,
    refund_rows: int,
    refund_amount: float,
) -> dict[str, Any]:
    top_category = categories[0] if categories else None
    top_channel = channels[0] if channels else None
    top_product = top_products[0] if top_products else None

    # Headline: the single most important thing a boss should hear first.
    if growth_pct is not None and growth_pct >= 0.02:
        headline = f"Revenue is growing — up {_pct(growth_pct)} in the last 30 days."
    elif growth_pct is not None and growth_pct <= -0.02:
        headline = f"Revenue is slowing — down {_pct(abs(growth_pct))} in the last 30 days."
    elif monthly_momentum is not None and monthly_momentum <= -0.02:
        headline = "Revenue is broadly steady, but the last three months are softer."
    else:
        headline = "Revenue is broadly steady."
    if top_category and top_category.get("share") is not None:
        headline += f" {top_category['name']} is the biggest revenue driver."

    # Summary: two short sentences with the numbers that matter.
    period = ""
    if pd.notna(start) and pd.notna(end):
        period = f" between {start:%b %Y} and {end:%b %Y}"
    summary = (
        f"You made {_money(revenue)} from {order_count:,} sales over {days:,} days{period}."
    )
    if growth_pct is not None:
        direction = "up" if growth_pct >= 0 else "down"
        summary += (
            f" The last 30 days are {direction} {_pct(abs(growth_pct))} compared with the previous 30."
        )
    elif monthly_momentum is not None:
        direction = "up" if monthly_momentum >= 0 else "down"
        summary += (
            f" The last three months are {direction} {_pct(abs(monthly_momentum))} compared with the previous three."
        )
    if strongest_month:
        summary += (
            f" Your strongest month was {strongest_month['period']} at {_money(strongest_month['revenue'])}."
        )

    highlights: list[dict[str, Any]] = [
        {
            "title": "Total revenue",
            "value": _money(revenue),
            "detail": f"{order_count:,} sales over {days:,} days",
            "tone": "accent",
        }
    ]
    if growth_pct is not None:
        highlights.append(
            {
                "title": "Last 30 days",
                "value": f"{growth_pct:+.1%}",
                "detail": "versus the previous 30 days",
                "tone": "success" if growth_pct >= 0 else "danger",
            }
        )
    elif monthly_momentum is not None:
        highlights.append(
            {
                "title": "Last 3 months",
                "value": f"{monthly_momentum:+.1%}",
                "detail": "versus the previous 3 months",
                "tone": "success" if monthly_momentum >= 0 else "danger",
            }
        )
    if avg_order_value is not None:
        highlights.append(
            {
                "title": "Average sale",
                "value": _money(avg_order_value),
                "detail": "revenue per transaction",
                "tone": "neutral",
            }
        )
    if top_category and top_category.get("share") is not None:
        highlights.append(
            {
                "title": "Top category",
                "value": str(top_category["name"]),
                "detail": f"{_pct(top_category['share'], 0)} of revenue",
                "tone": "accent",
            }
        )
    elif top_product and top_product.get("share") is not None:
        highlights.append(
            {
                "title": "Top product",
                "value": str(top_product["name"]),
                "detail": f"{_pct(top_product['share'], 0)} of revenue",
                "tone": "accent",
            }
        )
    if strongest_day:
        detail = f"highest average sales day"
        if strongest_day.get("vs_average") is not None:
            detail += f", {_pct(strongest_day['vs_average'])} vs an average day"
        highlights.append(
            {
                "title": "Strongest day",
                "value": str(strongest_day["name"]),
                "detail": detail,
                "tone": "neutral",
            }
        )

    watchouts: list[str] = []
    if growth_pct is not None and growth_pct < -0.02:
        watchouts.append(
            f"Revenue fell {_pct(abs(growth_pct))} in the last 30 days. Check pricing, stock and recent campaigns before assuming the trend will reverse."
        )
    elif monthly_momentum is not None and monthly_momentum < -0.02:
        watchouts.append(
            f"The last three months are {_pct(abs(monthly_momentum))} below the previous three. Watch whether this becomes a longer trend."
        )
    if coverage is not None and coverage < 0.8:
        watchouts.append(
            f"Sales were recorded on only {active_days:,} of {days:,} days ({_pct(coverage, 0)}). Missing days can make the forecast less reliable."
        )
    if refund_amount > 0:
        gross = revenue + refund_amount
        refund_share = (refund_amount / gross) if gross > 0 else None
        if refund_share is not None and refund_share >= 0.02:
            watchouts.append(
                f"Refunds removed {_money(refund_amount)} ({_pct(refund_share)} of gross sales). Review the main refund reasons."
            )
    if top_category and top_category.get("share") is not None and top_category["share"] >= 0.5:
        watchouts.append(
            f"{_pct(top_category['share'], 0)} of revenue comes from {top_category['name']}. That is a concentration risk if demand or supply changes."
        )
    if weakest_day and weakest_day.get("vs_average") is not None and weakest_day["vs_average"] <= -0.1:
        watchouts.append(
            f"{weakest_day['name']} is the softest day, {_pct(abs(weakest_day['vs_average']))} below an average day."
        )
    if not watchouts:
        watchouts.append(
            "No major red flags in the data. The main risk is normal uncertainty: past patterns may not repeat."
        )

    recommendations: list[str] = []
    if top_category and top_category.get("share") is not None:
        recommendations.append(
            f"Protect stock and marketing for {top_category['name']} — it drives {_pct(top_category['share'], 0)} of revenue."
        )
    if top_channel and top_channel.get("share") is not None:
        recommendations.append(
            f"Keep investing in {top_channel['name']}, your strongest campaign channel at {_pct(top_channel['share'], 0)} of revenue."
        )
    if weakest_day:
        recommendations.append(
            f"Test a small promotion or reminder on {weakest_day['name']} to lift the slowest day of the week."
        )
    if growth_pct is not None and growth_pct < 0:
        recommendations.append(
            "Compare the last 30 days with the previous month to find what changed, then focus on the products and channels that still grew."
        )
    recommendations.append(
        "Run the forecast next to turn these patterns into an expected revenue range for the coming weeks."
    )

    return {
        "headline": headline,
        "summary": summary,
        "highlights": highlights,
        "watchouts": watchouts,
        "recommendations": recommendations[:4],
    }


def build_insights(session: Session) -> dict[str, Any]:
    frames = session.load_frames()
    transactions = frames.get("transactions")
    if transactions is None or transactions.empty:
        raise ValueError("Upload a valid transactions dataset to see insights.")

    tr = transactions.copy()
    if "timestamp" not in tr.columns or "gross_revenue" not in tr.columns:
        raise ValueError("The transactions dataset needs timestamp and gross_revenue columns.")
    tr["timestamp"] = pd.to_datetime(tr["timestamp"], errors="coerce")
    tr["gross_revenue"] = pd.to_numeric(tr["gross_revenue"], errors="coerce")
    tr = tr[tr["timestamp"].notna()].copy()

    refund = pd.Series(False, index=tr.index)
    if "_is_refund" in tr.columns:
        refund = refund | tr["_is_refund"].fillna(False).astype(bool)
    elif "refund_flag" in tr.columns:
        refund = refund | tr["refund_flag"].fillna(False).astype(bool)
    else:
        refund = refund | (tr["gross_revenue"].fillna(0) < 0)
    tr["_is_refund"] = refund

    refund_rows = int(tr["_is_refund"].sum())
    refund_amount = float(tr.loc[tr["_is_refund"], "gross_revenue"].abs().sum())
    sales = tr[(~tr["_is_refund"]) & tr["gross_revenue"].notna()].copy()

    revenue = float(sales["gross_revenue"].sum()) if len(sales) else 0.0
    order_count = int(len(sales))
    avg_order_value = revenue / order_count if order_count else None

    quantity = None
    if "quantity" in sales.columns:
        qty = pd.to_numeric(sales["quantity"], errors="coerce")
        if qty.notna().any():
            quantity = float(qty.sum())

    start = tr["timestamp"].min()
    end = tr["timestamp"].max()
    days = int((end.normalize() - start.normalize()).days) + 1 if pd.notna(start) and pd.notna(end) else 0
    active_days = int(sales["timestamp"].dt.normalize().nunique()) if len(sales) else 0
    coverage = (active_days / days) if days else None
    daily_revenue = (revenue / days) if days else None

    # 30-day growth versus the previous 30 days. Only reported when both windows
    # contain enough history and a non-zero base.
    growth_pct = None
    if days >= 60:
        last_start = end.normalize() - pd.Timedelta(days=29)
        prev_start = end.normalize() - pd.Timedelta(days=59)
        prev_end = end.normalize() - pd.Timedelta(days=30)
        last_value = float(sales.loc[sales["timestamp"] >= last_start, "gross_revenue"].sum())
        prev_value = float(
            sales.loc[
                (sales["timestamp"] >= prev_start) & (sales["timestamp"] <= prev_end),
                "gross_revenue",
            ].sum()
        )
        if prev_value > 0:
            growth_pct = (last_value - prev_value) / prev_value

    # Monthly revenue, capped to the most recent 24 months so the chart stays readable.
    monthly: list[dict[str, Any]] = []
    if len(sales):
        by_month = (
            sales.assign(_month=sales["timestamp"].dt.to_period("M").astype(str))
            .groupby("_month")
            .agg(revenue=("gross_revenue", "sum"), transactions=("gross_revenue", "size"))
            .sort_index()
        )
        for period, row in by_month.tail(24).iterrows():
            monthly.append(
                {
                    "period": str(period),
                    "revenue": float(row["revenue"]),
                    "transactions": int(row["transactions"]),
                }
            )

    # Optional lookups: only used when the related dataset is present.
    products = frames.get("products")
    categories: list[dict[str, Any]] = []
    top_products: list[dict[str, Any]] = []
    product_labels: dict[str, str] = {}
    if products is not None and "product_id" in products.columns:
        prod = products.copy()
        prod["_key"] = prod["product_id"].astype(str)
        prod = prod.drop_duplicates("_key").set_index("_key")
        for pid, row in prod.iterrows():
            parts = [str(row.get("brand", "")).strip(), str(row.get("category", "")).strip()]
            product_labels[str(pid)] = " · ".join(part for part in parts if part and part.lower() != "nan") or str(pid)
        if "category" in prod.columns:
            category_map = {
                str(pid): str(row.get("category", "Uncategorised"))
                for pid, row in prod.iterrows()
            }
            sales["_category"] = sales["product_id"].astype(str).map(category_map) if "product_id" in sales.columns else None
            if sales["_category"].notna().any():
                categories = _top_table(sales.dropna(subset=["_category"]), "_category")

    campaigns = frames.get("campaigns")
    channels: list[dict[str, Any]] = []
    if campaigns is not None and "campaign_id" in campaigns.columns and "channel" in campaigns.columns:
        camp = campaigns.copy()
        camp["_key"] = camp["campaign_id"].astype(str)
        camp = camp.drop_duplicates("_key").set_index("_key")
        channel_map = {str(cid): str(row.get("channel", "Unknown")) for cid, row in camp.iterrows()}
        sales["_channel"] = sales["campaign_id"].astype(str).map(channel_map) if "campaign_id" in sales.columns else None
        if sales["_channel"].notna().any():
            channels = _top_table(sales.dropna(subset=["_channel"]), "_channel")

    if "product_id" in sales.columns:
        sale_products = sales.copy()
        sale_products["_product"] = sale_products["product_id"].astype(str).map(product_labels)
        sale_products["_product"] = sale_products["_product"].fillna(sale_products["product_id"].astype(str))
        top_products = _top_table(sale_products, "_product")

    strongest_month = max(monthly, key=lambda row: row["revenue"]) if monthly else None
    monthly_momentum = _monthly_momentum(monthly)
    strongest_day, weakest_day = _weekday_strength(sales)
    quality = (session.validation or {}).get("quality_score")

    insights: list[str] = []
    insights.append(
        f"Revenue reached {_money(revenue)} from {order_count:,} sales over {days:,} days."
    )
    if growth_pct is not None:
        direction = "up" if growth_pct >= 0 else "down"
        insights.append(
            f"Revenue is {direction} {abs(growth_pct):.1%} in the last 30 days compared with the previous 30."
        )
    if avg_order_value is not None:
        insights.append(f"Average order value is {_money(avg_order_value)}.")
    if strongest_month:
        insights.append(
            f"{strongest_month['period']} was the strongest month at {_money(strongest_month['revenue'])}."
        )
    if categories:
        insights.append(
            f"{categories[0]['name']} leads product categories with {categories[0]['share']:.0%} of revenue."
        )
    if channels:
        insights.append(
            f"{channels[0]['name']} is the top campaign channel with {channels[0]['share']:.0%} of revenue."
        )
    if coverage is not None:
        insights.append(f"Sales occurred on {active_days:,} of {days:,} days ({coverage:.0%} coverage).")

    notes: list[str] = ["Revenue excludes refunded transactions."]
    if refund_rows:
        notes.append(f"{refund_rows:,} refunds ({_money(refund_amount)}) were excluded from these totals.")
    if not categories:
        notes.append("Upload the products dataset to see category insights.")
    if not channels:
        notes.append("Upload the campaigns dataset to see channel insights.")

    story = _build_data_story(
        revenue=revenue,
        order_count=order_count,
        days=days,
        start=start,
        end=end,
        avg_order_value=avg_order_value,
        growth_pct=growth_pct,
        monthly_momentum=monthly_momentum,
        strongest_month=strongest_month,
        categories=categories,
        channels=channels,
        top_products=top_products,
        strongest_day=strongest_day,
        weakest_day=weakest_day,
        coverage=coverage,
        active_days=active_days,
        refund_rows=refund_rows,
        refund_amount=refund_amount,
    )

    return to_jsonable(
        {
            "session_id": session.id,
            "kpis": {
                "revenue": revenue,
                "transactions": order_count,
                "avg_order_value": avg_order_value,
                "quantity": quantity,
                "days": days,
                "active_days": active_days,
                "coverage": coverage,
                "avg_daily_revenue": daily_revenue,
                "growth_pct": growth_pct,
                "monthly_momentum": monthly_momentum,
                "refund_rows": refund_rows,
                "refund_amount": refund_amount,
                "quality_score": quality,
                "strongest_month": strongest_month,
                "strongest_day": strongest_day,
                "weakest_day": weakest_day,
            },
            "monthly": monthly,
            "top_categories": categories,
            "top_channels": channels,
            "top_products": top_products,
            "insights": insights[:7],
            "notes": notes,
            **story,
        }
    )


def build_forecast_story(result: dict[str, Any], insights: dict[str, Any]) -> dict[str, Any]:
    """Plain-language summary of a completed forecast, written for a business owner."""
    best = result.get("best_model", {}) or {}
    metrics = best.get("metrics") or {}
    forecast = result.get("forecast", {}) or {}
    rows = forecast.get("forecast", []) or []
    reliability = result.get("reliability", {}) or {}
    series = result.get("series_summary", {}) or {}
    horizon = int(result.get("horizon") or len(rows) or 0)
    total = forecast.get("total_predicted")
    average = forecast.get("average_per_period")
    history_mean = series.get("mean")
    unit, units = _period_words(result.get("frequency_label", ""))

    predicted = [float(row.get("predicted") or 0) for row in rows if row.get("predicted") is not None]
    low = min(predicted) if predicted else None
    high = max(predicted) if predicted else None
    lower_total = None
    upper_total = None
    if rows:
        lower_vals = [float(row.get("lower80") or 0) for row in rows if row.get("lower80") is not None]
        upper_vals = [float(row.get("upper80") or 0) for row in rows if row.get("upper80") is not None]
        if len(lower_vals) == len(rows):
            lower_total = sum(lower_vals)
        if len(upper_vals) == len(rows):
            upper_total = sum(upper_vals)

    change = None
    if average is not None and history_mean not in (None, 0):
        change = (float(average) - float(history_mean)) / abs(float(history_mean))

    if change is not None and change >= 0.02:
        headline = f"The forecast points to higher revenue over the next {horizon} {units}."
    elif change is not None and change <= -0.02:
        headline = f"The forecast points to lower revenue over the next {horizon} {units}."
    else:
        headline = f"Revenue should stay close to its recent level over the next {horizon} {units}."

    summary = (
        f"The selected model expects {_money(total)} in total over the next {horizon} {units}, "
        f"an average of {_money(average)} per {unit}."
    )
    if lower_total is not None and upper_total is not None:
        summary += (
            f" A reasonable planning range is {_money(lower_total)} to {_money(upper_total)} "
            f"at the 80% confidence level."
        )
    if change is not None:
        direction = "above" if change >= 0 else "below"
        summary += f" The average is {_pct(abs(change))} {direction} the historical average."

    highlights = [
        {
            "title": "Expected total",
            "value": _money(total),
            "detail": f"next {horizon} {units}",
            "tone": "accent",
        },
        {
            "title": "Average per period",
            "value": _money(average),
            "detail": "expected revenue",
            "tone": "neutral",
        },
        {
            "title": "Best model",
            "value": str(best.get("label") or "Selected model"),
            "detail": f"validation error {_pct(metrics.get('wape'))}",
            "tone": "accent",
        },
        {
            "title": "Forecast confidence",
            "value": str(reliability.get("level") or "unknown").title(),
            "detail": "based on past accuracy and data quality",
            "tone": "success" if reliability.get("level") == "high" else "warning" if reliability.get("level") == "medium" else "danger",
        },
    ]
    if low is not None and high is not None:
        highlights.append(
            {
                "title": "Period range",
                "value": f"{_money(low)} – {_money(high)}",
                "detail": "lowest to highest expected period",
                "tone": "neutral",
            }
        )

    watchouts: list[str] = []
    wape = metrics.get("wape")
    if wape is not None and wape > 0.2:
        watchouts.append(
            f"The model's validation error is {_pct(wape)}, which is high. Treat the forecast as a direction, not a precise number."
        )
    elif wape is not None:
        watchouts.append(
            f"The model's validation error is {_pct(wape)}. Actual revenue will differ; use the planning range for decisions."
        )
    for warning in (result.get("warnings") or [])[:2]:
        message = str(warning.get("message") or "").strip()
        if message:
            watchouts.append(message)
    if not watchouts:
        watchouts.append("Forecasts are estimates based on past patterns and will not match actual revenue exactly.")

    recommendations: list[str] = []
    if total is not None:
        recommendations.append(
            f"Plan for about {_money(total)} over the next {horizon} {units}, and keep the {_money(lower_total)}–{_money(upper_total)} range in mind."
            if lower_total is not None and upper_total is not None
            else f"Plan for about {_money(total)} over the next {horizon} {units}."
        )
    if change is not None and change < 0:
        recommendations.append(
            "The forecast is below recent history. Review pricing, stock and campaigns now rather than waiting for the slowdown to show up in sales."
        )
    top_category = (insights.get("top_categories") or [None])[0]
    if top_category:
        recommendations.append(
            f"Keep stock and marketing focused on {top_category['name']}, the category that drives {_pct(top_category.get('share'), 0)} of revenue."
        )
    recommendations.append(
        "Re-run the forecast every month as new sales arrive, so the plan stays current."
    )

    return {
        "headline": headline,
        "summary": summary,
        "highlights": highlights,
        "watchouts": watchouts[:3],
        "recommendations": recommendations[:3],
    }
