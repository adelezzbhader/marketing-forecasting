"""Application pipeline: configuration, training orchestration and result enrichment."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .aggregation import prepare_series
from .config import DEFAULT_HORIZON, FREQUENCIES
from .engine import MODEL_CATALOG, available_models, train_and_evaluate
from .insights import build_forecast_story, build_insights
from .store import Session
from .utils import safe_float, to_jsonable


TARGET_LABELS = {
    "revenue": "Revenue",
    "transactions": "Transaction count",
    "quantity": "Quantity sold",
}
HORIZON_LIMITS = {"D": 365, "W": 104, "M": 36}


def normalize_config(raw: dict[str, Any] | Any) -> dict[str, Any]:
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump()
    raw = dict(raw or {})
    config = {
        "target": str(raw.get("target") or "revenue"),
        "frequency": str(raw.get("frequency") or "D").upper(),
        "horizon": int(raw.get("horizon") or DEFAULT_HORIZON["D"]),
        "models": list(raw.get("models") or []),
        "refund_treatment": str(raw.get("refund_treatment") or "exclude"),
        "missing_policy": str(raw.get("missing_policy") or "auto"),
        "filters": dict(raw.get("filters") or {}),
        "use_auto_selection": bool(raw.get("use_auto_selection", True)),
    }
    if config["frequency"] not in FREQUENCIES:
        raise ValueError("Frequency must be one of: D (daily), W (weekly), M (monthly).")
    if config["target"] not in TARGET_LABELS:
        raise ValueError("Target must be one of: revenue, transactions, quantity.")
    if config["refund_treatment"] not in {"exclude", "include"}:
        raise ValueError("refund_treatment must be 'exclude' or 'include'.")
    if config["missing_policy"] not in {"auto", "zero", "interpolate", "drop"}:
        raise ValueError("missing_policy must be one of: auto, zero, interpolate, drop.")
    limit = HORIZON_LIMITS[config["frequency"]]
    if config["horizon"] < 1 or config["horizon"] > limit:
        raise ValueError(f"Horizon must be between 1 and {limit} for {FREQUENCIES[config['frequency']]['label'].lower()} data.")
    unknown = [m for m in config["models"] if m not in MODEL_CATALOG and m != "auto"]
    if unknown:
        raise ValueError("Unknown model(s): " + ", ".join(unknown))
    allowed_filters = {"product_category", "campaign_channel", "product_id", "campaign_id"}
    config["filters"] = {k: v for k, v in config["filters"].items() if k in allowed_filters and v not in (None, "")}
    if config["use_auto_selection"] or not config["models"]:
        config["models"] = ["auto"]
    return config


def _filter_options(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    tr = frames.get("transactions")
    products = frames.get("products")
    campaigns = frames.get("campaigns")
    categories: list[str] = []
    channels: list[str] = []
    products_options: list[dict[str, Any]] = []
    campaigns_options: list[dict[str, Any]] = []

    if products is not None and "category" in products.columns:
        categories = sorted({str(v) for v in products["category"].dropna().unique()})[:300]

    if campaigns is not None and "channel" in campaigns.columns:
        channels = sorted({str(v) for v in campaigns["channel"].dropna().unique()})

    if tr is not None and "product_id" in tr.columns:
        counts = tr["product_id"].dropna().astype("string").value_counts().head(60)
        if products is not None and "product_id" in products.columns:
            lookup = (
                products.assign(_key=products["product_id"].astype(str))
                .drop_duplicates("_key")
                .set_index("_key")
            )
            for pid, count in counts.items():
                try:
                    row = lookup.loc[str(pid)]
                    label = f"{pid} · {row.get('brand', '')} · {row.get('category', '')}".strip(" ·")
                except Exception:
                    label = str(pid)
                products_options.append({"value": str(pid), "label": label, "transactions": int(count)})
        else:
            products_options = [{"value": str(pid), "label": str(pid), "transactions": int(count)} for pid, count in counts.items()]

    if tr is not None and "campaign_id" in tr.columns:
        counts = tr["campaign_id"].dropna().astype("string").value_counts()
        counts = counts[counts.index != "0"].head(60)
        if campaigns is not None and "campaign_id" in campaigns.columns:
            lookup = (
                campaigns.assign(_key=campaigns["campaign_id"].astype(str))
                .drop_duplicates("_key")
                .set_index("_key")
            )
            for cid, count in counts.items():
                try:
                    row = lookup.loc[str(cid)]
                    label = f"Campaign {cid} · {row.get('channel', '')} · {row.get('objective', '')}".strip(" ·")
                except Exception:
                    label = f"Campaign {cid}"
                campaigns_options.append({"value": str(cid), "label": label, "transactions": int(count)})
        else:
            campaigns_options = [{"value": str(cid), "label": f"Campaign {cid}", "transactions": int(count)} for cid, count in counts.items()]

    return {
        "product_categories": categories,
        "campaign_channels": channels,
        "products": products_options,
        "campaigns": campaigns_options,
    }


def build_configure_response(session: Session, raw_config: dict[str, Any] | Any) -> dict[str, Any]:
    config = normalize_config(raw_config)
    frames = session.load_frames()
    if "transactions" not in frames:
        raise ValueError("Upload and validate a transactions dataset before configuring a forecast.")

    series = prepare_series(frames, config)
    summary = series["summary"]
    n = summary["periods"]
    availability = available_models(n, config["frequency"])
    freq = config["frequency"]

    targets = [{"key": "revenue", "label": "Revenue", "available": "gross_revenue" in frames["transactions"].columns}]
    targets.append({"key": "transactions", "label": "Transaction count", "available": True})
    targets.append(
        {
            "key": "quantity",
            "label": "Quantity sold",
            "available": "quantity" in frames["transactions"].columns,
        }
    )

    warnings = list(series["warnings"])
    if config["horizon"] > max(1, n // 3):
        warnings.append(
            {
                "severity": "warning",
                "code": "horizon_beyond_safe_range",
                "message": f"A {config['horizon']}-period horizon is more than one third of the {n}-period history.",
                "recommendation": f"Consider a horizon of {max(1, n // 10)} periods or less for a more stable evaluation.",
            }
        )
    if config["horizon"] not in FREQUENCIES[freq]["horizons"]:
        warnings.append(
            {
                "severity": "info",
                "code": "custom_horizon",
                "message": "A custom forecast horizon is selected.",
                "recommendation": "The suggested horizons are tuned to the selected frequency and available history.",
            }
        )

    supp_level = "ok"
    if any(w.get("severity") == "warning" for w in warnings):
        supp_level = "caution"
    if n < FREQUENCIES[freq]["min_points"]:
        supp_level = "insufficient"

    return to_jsonable(
        {
            "session_id": session.id,
            "config": config,
            "options": {
                "targets": targets,
                "frequencies": [
                    {"key": key, "label": val["label"], "horizons": val["horizons"], "min_points": val["min_points"]}
                    for key, val in FREQUENCIES.items()
                ],
                "horizons": FREQUENCIES[freq]["horizons"],
                "horizon_limits": HORIZON_LIMITS,
                "models": list(availability.values()),
                "filters": _filter_options(frames),
                "refund_treatments": [
                    {"key": "exclude", "label": "Exclude refunds (recommended)", "description": "Refunded transactions are removed from revenue, counts and quantity."},
                    {"key": "include", "label": "Include refunds (net revenue)", "description": "Refund rows remain in the data; their negative revenue reduces net revenue."},
                ],
                "missing_policies": [
                    {"key": "auto", "label": "Auto (recommended)", "description": "Short gaps are treated as zero activity; longer gaps are interpolated and flagged. Missing periods are never silently hidden."},
                    {"key": "interpolate", "label": "Interpolate all gaps", "description": "Linearly interpolate periods without transactions and flag them as imputed."},
                    {"key": "zero", "label": "Treat gaps as zero", "description": "Assume the extract is complete and missing periods genuinely had no revenue."},
                    {"key": "drop", "label": "Drop missing periods", "description": "Exclude unobserved periods from the series (may create irregular intervals)."},
                ],
            },
            "series": summary,
            "warnings": warnings,
            "sufficiency": {
                "level": supp_level,
                "min_points": FREQUENCIES[freq]["min_points"],
                "points": n,
                "max_safe_horizon": max(1, n // 3),
                "recommended_horizon": DEFAULT_HORIZON[freq],
                "messages": [w.get("message") for w in warnings if w.get("severity") == "warning"],
            },
            "datasets": {
                "transactions": bool("transactions" in frames),
                "products": bool("products" in frames),
                "campaigns": bool("campaigns" in frames),
                "customers": bool("customers" in frames),
                "events": bool("events" in frames),
            },
        }
    )


def _campaign_context(frames: dict[str, pd.DataFrame], forecast_dates: list[str]) -> dict[str, Any]:
    campaigns = frames.get("campaigns")
    if campaigns is None or not forecast_dates:
        return {"available": False, "note": "No campaign metadata was uploaded."}
    required = {"start_date", "end_date"}
    if not required.issubset(campaigns.columns):
        return {"available": False, "note": "Campaign metadata lacks start_date/end_date."}
    try:
        start = pd.to_datetime(min(forecast_dates))
        end = pd.to_datetime(max(forecast_dates))
    except Exception:
        return {"available": False, "note": "Forecast dates could not be parsed."}
    work = campaigns.copy()
    work["start_date"] = pd.to_datetime(work["start_date"], errors="coerce")
    work["end_date"] = pd.to_datetime(work["end_date"], errors="coerce")
    work = work.dropna(subset=["start_date", "end_date"])
    overlap = work[(work["start_date"] <= end) & (work["end_date"] >= start)]
    items = []
    for _, row in overlap.head(12).iterrows():
        items.append(
            {
                "channel": str(row.get("channel", "Unknown")),
                "objective": str(row.get("objective", "")) if pd.notna(row.get("objective")) else None,
                "start_date": str(row.get("start_date").date()) if pd.notna(row.get("start_date")) else None,
                "end_date": str(row.get("end_date").date()) if pd.notna(row.get("end_date")) else None,
                "expected_uplift": safe_float(row.get("expected_uplift")),
            }
        )
    return {
        "available": True,
        "overlapping_campaigns": items,
        "total_overlapping": int(len(overlap)),
        "note": (
            "Campaign periods that overlap the forecast window are listed for context only. "
            "They were NOT used as predictors, and expected_uplift is a planning assumption, not measured performance."
        ),
    }


def build_training_result(
    session: Session,
    raw_config: dict[str, Any] | Any,
    progress=None,
) -> dict[str, Any]:
    config = normalize_config(raw_config)
    frames = session.load_frames()
    if "transactions" not in frames:
        raise ValueError("No usable transactions dataset is available.")

    if progress:
        progress("Aggregating", 5, "Building the forecasting series from transactions")
    series = prepare_series(frames, config)
    requested = config["models"]
    if requested == ["auto"]:
        requested_models = None
    else:
        requested_models = requested

    result = train_and_evaluate(series, requested_models=requested_models, progress=progress)

    # ---- enrich with data quality, campaign context and limitations ------
    quality = session.validation or {}
    dataset_summary = {}
    for dtype, report in (session.reports or {}).items():
        dataset_summary[dtype] = {
            "filename": report.get("filename"),
            "rows": report.get("rows"),
            "columns": report.get("columns"),
            "quality_score": report.get("quality_score"),
            "missing_total": report.get("missing_total"),
            "duplicate_keys": report.get("duplicate_keys"),
            "date_range": report.get("date_range"),
        }

    forecast_dates = [row["date"] for row in result["forecast"]["forecast"]]
    campaign_context = _campaign_context(frames, forecast_dates)

    result["job_context"] = {
        "session_id": session.id,
        "demo": session.demo,
        "config": config,
        "datasets": dataset_summary,
        "validation_summary": {
            "ready": quality.get("ready"),
            "quality_score": quality.get("quality_score"),
            "errors_count": quality.get("errors_count"),
            "warnings_count": quality.get("warnings_count"),
            "relationships": quality.get("relationships", []),
        },
        "campaign_context": campaign_context,
        "preprocessing": {
            "notes": series.get("notes", []),
            "outliers": series.get("outliers", []),
            "filters": series["summary"].get("filters", {}),
            "missing_policy": config["missing_policy"],
            "refund_treatment": config["refund_treatment"],
            "rows_used": series["summary"].get("row_count_used"),
            "refunds": series["summary"].get("refund_rows"),
        },
    }

    limitations = [
        "Forecasts are conditional projections based on historical patterns, not guarantees.",
        "Prediction intervals are estimates of uncertainty and are not guaranteed minimum/maximum values.",
        "Structural breaks, pricing changes, competitors and future campaigns are not captured unless they are represented in the training data.",
        "Correlation between a campaign and revenue does not demonstrate that the campaign caused the change.",
        "The model was selected on a chronological validation window; future performance may differ.",
    ]
    if result.get("test_metrics") and result["test_metrics"].get("wape") is not None:
        limitations.append(
            f"The untouched final holdout produced WAPE {result['test_metrics']['wape']:.1%}; this is an additional, stricter performance indicator."
        )
    if result.get("best_model", {}).get("metrics", {}).get("mape") is None:
        limitations.append("MAPE is not reported because too many actual values are zero or close to zero.")
    if series["summary"].get("missing_periods"):
        limitations.append(
            f"{series['summary']['missing_periods']} period(s) had no transactions and were imputed for modelling. They remain marked as unobserved in the historical view."
        )
    if campaign_context.get("available") and campaign_context.get("total_overlapping", 0):
        limitations.append("Campaign metadata overlaps the forecast window but was not used as a future predictor.")
    result["limitations"] = limitations

    result["config"] = config
    try:
        data_insights = build_insights(session)
        result["business_summary"] = build_forecast_story(result, data_insights)
    except Exception:
        result["business_summary"] = None
    if progress:
        progress("Complete", 100, "Forecast, evaluation and exports are ready")
    return to_jsonable(result)
