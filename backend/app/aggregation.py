"""Aggregation of transactions into a clean, calendar-complete time series.

Design decisions
----------------
* Refunds are excluded by default (or included as negative revenue when requested).
* Periods without transactions are marked as *unobserved*, never silently treated as
  zero. The missing-value policy is explicit and reported.
* Outliers are detected and reported, but never removed automatically.
* Metadata joins (category/channel) are performed through de-duplicated 1:1 lookups,
  so a transaction is never duplicated by a join.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .config import FREQUENCIES
from .utils import safe_float, to_jsonable


def _period_start(series: pd.Series, freq: str) -> pd.Series:
    ts = pd.to_datetime(series)
    if freq == "D":
        return ts.dt.normalize()
    if freq == "W":
        return (ts - pd.to_timedelta(ts.dt.weekday, unit="D")).dt.normalize()
    if freq == "M":
        return ts.dt.to_period("M").dt.start_time
    raise ValueError("Unsupported frequency")


def period_label(date: Any, freq: str) -> str:
    ts = pd.Timestamp(date)
    if freq == "D":
        return ts.strftime("%Y-%m-%d")
    if freq == "W":
        start = ts.normalize()
        end = start + pd.Timedelta(days=6)
        return f"{start:%Y-%m-%d} – {end:%Y-%m-%d}"
    return ts.strftime("%Y-%m")


def _calendar(start: pd.Timestamp, end: pd.Timestamp, freq: str) -> pd.DatetimeIndex:
    if freq == "D":
        return pd.date_range(start=start.normalize(), end=end.normalize(), freq="D")
    if freq == "W":
        return pd.date_range(start=start.normalize(), end=end.normalize(), freq="7D")
    return pd.date_range(start=start.normalize().replace(day=1), end=end, freq="MS")


def _lookup(
    df: pd.DataFrame | None,
    key: str,
    value: str,
    label: str,
) -> dict[str, str] | None:
    if df is None or key not in df.columns or value not in df.columns:
        return None
    working = df[[key, value]].dropna(subset=[key]).drop_duplicates(subset=[key], keep="first")
    return {str(k): str(v) for k, v in zip(working[key], working[value])}


def prepare_series(
    frames: dict[str, pd.DataFrame],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Build one task-specific time series. Only the tables required for the task are used."""
    target = config.get("target", "revenue")
    freq = str(config.get("frequency", "D")).upper()
    if freq not in FREQUENCIES:
        raise ValueError("Frequency must be one of D, W or M.")
    horizon = int(config.get("horizon", 30))
    filters = config.get("filters") or {}
    refund_treatment = config.get("refund_treatment", "exclude")
    missing_policy = config.get("missing_policy", "auto")

    if "transactions" not in frames:
        raise ValueError("The transactions dataset is required for this forecast.")

    tr = frames["transactions"].copy()
    notes: list[str] = []
    warnings: list[dict[str, Any]] = []

    if "timestamp" not in tr.columns:
        raise ValueError("transactions has no usable timestamp column.")
    tr["timestamp"] = pd.to_datetime(tr["timestamp"], errors="coerce")
    invalid_ts = int(tr["timestamp"].isna().sum())
    tr = tr[tr["timestamp"].notna()].copy()
    if invalid_ts:
        notes.append(f"{invalid_ts:,} transactions with invalid timestamps were excluded from the series.")

    # ---- filters ---------------------------------------------------------
    filters_applied: dict[str, Any] = {}
    product_category = filters.get("product_category")
    campaign_channel = filters.get("campaign_channel")
    product_id = filters.get("product_id")
    campaign_id = filters.get("campaign_id")

    if product_category:
        mapping = _lookup(frames.get("products"), "product_id", "category", "products")
        if mapping is None:
            raise ValueError("Filtering by product category requires the products dataset with product_id and category.")
        allowed = {pid for pid, cat in mapping.items() if cat == str(product_category)}
        if not allowed:
            raise ValueError(f"Product category '{product_category}' was not found in products.")
        if "product_id" not in tr.columns:
            raise ValueError("transactions has no product_id column, so it cannot be filtered by category.")
        before = len(tr)
        tr = tr[tr["product_id"].astype("string").isin(allowed)].copy()
        filters_applied["product_category"] = {"value": str(product_category), "rows_removed": before - len(tr)}

    if campaign_channel:
        mapping = _lookup(frames.get("campaigns"), "campaign_id", "channel", "campaigns")
        if mapping is None:
            raise ValueError("Filtering by campaign channel requires the campaigns dataset with campaign_id and channel.")
        allowed = {cid for cid, channel in mapping.items() if channel == str(campaign_channel)}
        if not allowed:
            raise ValueError(f"Campaign channel '{campaign_channel}' was not found in campaigns.")
        if "campaign_id" not in tr.columns:
            raise ValueError("transactions has no campaign_id column, so it cannot be filtered by channel.")
        before = len(tr)
        tr = tr[tr["campaign_id"].astype("string").isin(allowed)].copy()
        filters_applied["campaign_channel"] = {"value": str(campaign_channel), "rows_removed": before - len(tr)}

    if product_id:
        if "product_id" not in tr.columns:
            raise ValueError("transactions has no product_id column.")
        before = len(tr)
        tr = tr[tr["product_id"].astype("string") == str(product_id)].copy()
        filters_applied["product_id"] = {"value": str(product_id), "rows_removed": before - len(tr)}
    if campaign_id:
        if "campaign_id" not in tr.columns:
            raise ValueError("transactions has no campaign_id column.")
        before = len(tr)
        tr = tr[tr["campaign_id"].astype("string") == str(campaign_id)].copy()
        filters_applied["campaign_id"] = {"value": str(campaign_id), "rows_removed": before - len(tr)}

    if len(tr) == 0:
        raise ValueError("The selected filters leave no transactions. Relax the filters and try again.")

    # ---- refunds ---------------------------------------------------------
    if "refund_flag" in tr.columns:
        refund = tr["refund_flag"].fillna(False).astype(bool)
    else:
        refund = pd.Series(False, index=tr.index)
    if "_is_refund" in tr.columns:
        refund = refund | tr["_is_refund"].fillna(False).astype(bool)
    elif "gross_revenue" in tr.columns:
        refund = refund | (tr["gross_revenue"].fillna(0) < 0)
    tr["_is_refund"] = refund
    refund_rows = int(tr["_is_refund"].sum())

    if refund_treatment == "exclude":
        tr = tr[~tr["_is_refund"]].copy()
        notes.append(f"{refund_rows:,} refunded transactions were excluded from the target.")
    else:
        notes.append(
            f"{refund_rows:,} refunded transactions were included. Revenue is net of refunds; "
            "transaction counts include refund events."
        )
    if len(tr) == 0:
        raise ValueError("No non-refunded transactions remain after applying the refund treatment.")

    # ---- target ----------------------------------------------------------
    if target == "revenue":
        if "gross_revenue" not in tr.columns:
            raise ValueError("gross_revenue is required for revenue forecasting.")
        missing_revenue = int(tr["gross_revenue"].isna().sum())
        if missing_revenue:
            notes.append(f"{missing_revenue:,} transactions without a revenue value were excluded from the revenue target.")
            tr = tr[tr["gross_revenue"].notna()].copy()
        if len(tr) == 0:
            raise ValueError("No usable revenue values were found after cleaning.")
        tr["_value"] = pd.to_numeric(tr["gross_revenue"], errors="coerce")
        target_label = "Revenue"
    elif target == "transactions":
        tr["_value"] = 1.0
        target_label = "Transaction count"
    elif target == "quantity":
        if "quantity" not in tr.columns:
            raise ValueError("quantity is required for quantity forecasting.")
        missing_qty = int(tr["quantity"].isna().sum())
        if missing_qty:
            notes.append(f"{missing_qty:,} transactions without quantity were excluded from the quantity target.")
            tr = tr[tr["quantity"].notna()].copy()
        tr["_value"] = pd.to_numeric(tr["quantity"], errors="coerce")
        target_label = "Quantity sold"
    else:
        raise ValueError("Unsupported forecasting target.")

    tr["_period"] = _period_start(tr["timestamp"], freq)

    grouped = tr.groupby("_period", sort=True)
    aggregated = pd.DataFrame(
        {
            "value": grouped["_value"].sum(min_count=1),
            "transactions": grouped.size(),
            "refunds": grouped["_is_refund"].sum(),
        }
    )
    if "quantity" in tr.columns:
        aggregated["quantity"] = grouped["quantity"].sum(min_count=1)
    aggregated = aggregated.reset_index().rename(columns={"_period": "period_start"})

    start = pd.Timestamp(aggregated["period_start"].min())
    end = pd.Timestamp(aggregated["period_start"].max())
    calendar = _calendar(start, end, freq)
    full = pd.DataFrame({"period_start": calendar})
    merged = full.merge(aggregated, on="period_start", how="left")
    merged["observed"] = merged["value"].notna()
    merged["transactions"] = merged["transactions"].fillna(0).astype(int)
    merged["refunds"] = merged["refunds"].fillna(0).astype(int)
    merged["imputed"] = False
    merged["imputation"] = "observed"
    merged["is_outlier"] = False
    merged["outlier_z"] = np.nan

    missing_index = merged.index[~merged["observed"]]
    missing_count = len(missing_index)
    gap_limit = {"D": 2, "W": 1, "M": 1}[freq]
    missing_policy = str(missing_policy or "auto").lower()

    if missing_count:
        # Identify consecutive runs of missing periods.
        runs: list[list[int]] = []
        current: list[int] = []
        for idx in merged.index:
            if not bool(merged.at[idx, "observed"]):
                current.append(idx)
            elif current:
                runs.append(current)
                current = []
        if current:
            runs.append(current)

        if missing_policy == "zero":
            fill_values = 0.0
            merged.loc[missing_index, "value"] = fill_values
            merged.loc[missing_index, "imputation"] = "zero"
            merged.loc[missing_index, "imputed"] = True
            notes.append(f"{missing_count:,} periods without transactions were set to zero as explicitly requested.")
        elif missing_policy == "drop":
            dropped = merged.loc[missing_index, ["period_start"]].copy()
            merged = merged.drop(index=missing_index).reset_index(drop=True)
            merged["imputed"] = False
            notes.append(
                f"{missing_count:,} periods without transactions were dropped. The remaining series may have irregular time intervals."
            )
        else:  # auto / interpolate
            filled = False
            for run in runs:
                if missing_policy == "auto" and len(run) > gap_limit:
                    # Long gaps are interpolated but flagged; zero is never assumed.
                    merged.loc[run, "imputation"] = "interpolated_long_gap"
                    merged.loc[run, "imputed"] = True
                    filled = True
                else:
                    method = "zero_short_gap" if (missing_policy == "auto" and len(run) <= gap_limit) else "interpolated"
                    merged.loc[run, "imputation"] = method
                    merged.loc[run, "imputed"] = True
                    if method == "zero_short_gap":
                        merged.loc[run, "value"] = 0.0
                    else:
                        filled = True
            if filled:
                merged["value"] = merged["value"].interpolate(method="linear", limit_direction="both")
            # Anything still missing gets linear interpolation.
            if merged["value"].isna().any():
                merged["value"] = merged["value"].interpolate(method="linear", limit_direction="both")
                merged.loc[missing_index, "imputation"] = merged.loc[missing_index, "imputation"].replace(
                    "observed", "interpolated"
                )
            long_gaps = [run for run in runs if len(run) > gap_limit]
            if long_gaps:
                warnings.append(
                    {
                        "severity": "warning",
                        "code": "long_data_gaps",
                        "message": f"{len(long_gaps)} gap(s) longer than {gap_limit} periods were found (longest: {max(len(r) for r in long_gaps)} periods).",
                        "recommendation": "These periods are marked as unobserved and linearly interpolated only for model training. Verify whether the extract is complete.",
                    }
                )
            notes.append(
                f"{missing_count:,} periods without transactions were imputed ({missing_policy} policy). "
                "They remain marked as unobserved and are never reported as genuine zero-revenue observations."
            )
    else:
        notes.append("The aggregated series has no missing periods at the selected frequency.")

    if len(merged) < 3:
        raise ValueError("Fewer than 3 periods remain after aggregation. Choose a finer frequency or upload more history.")

    # ---- outlier diagnostics --------------------------------------------
    values = merged["value"].astype(float)
    median = float(np.nanmedian(values))
    mad = float(np.nanmedian(np.abs(values - median)))
    if mad > 0:
        robust_z = 0.6745 * (values - median) / mad
    else:
        std = float(np.nanstd(values))
        robust_z = (values - median) / std if std > 0 else pd.Series(0.0, index=values.index)
    merged["outlier_z"] = robust_z
    merged["is_outlier"] = robust_z.abs() > 3.5
    outliers = []
    for idx in merged.index[merged["is_outlier"]]:
        outliers.append(
            {
                "date": to_jsonable(merged.at[idx, "period_start"]),
                "label": period_label(merged.at[idx, "period_start"], freq),
                "value": safe_float(merged.at[idx, "value"]),
                "z_score": safe_float(merged.at[idx, "outlier_z"]),
            }
        )
    if outliers:
        notes.append(
            f"{len(outliers)} unusually large/small observations were flagged (robust z-score > 3.5). "
            "They were kept in the data; legitimate spikes such as promotions must not be removed automatically."
        )

    merged["period_label"] = merged["period_start"].apply(lambda d: period_label(d, freq))
    merged = merged.sort_values("period_start").reset_index(drop=True)

    # ---- sufficiency checks ---------------------------------------------
    freq_cfg = FREQUENCIES[freq]
    n = len(merged)
    if n < freq_cfg["min_points"]:
        raise ValueError(
            f"Only {n} {freq_cfg['label'].lower()} periods are available. "
            f"At least {freq_cfg['min_points']} are needed for a defensible forecast at this frequency."
        )

    if n < freq_cfg["season_length"] * 2:
        warnings.append(
            {
                "severity": "warning",
                "code": "limited_seasonality",
                "message": f"{n} periods cover less than two seasonal cycles ({freq_cfg['season_length']} periods per cycle). Seasonal models may be unreliable.",
                "recommendation": "Prefer simpler models or a coarser frequency, and interpret seasonal patterns cautiously.",
            }
        )
    if horizon > n * 0.5:
        warnings.append(
            {
                "severity": "warning",
                "code": "horizon_large_relative_to_history",
                "message": f"The requested horizon ({horizon} periods) is more than half of the available history ({n} periods).",
                "recommendation": "Request a shorter horizon or upload a longer history. Predictions this far ahead are highly uncertain.",
            }
        )
    elif horizon > n * 0.25:
        warnings.append(
            {
                "severity": "warning",
                "code": "horizon_moderately_long",
                "message": f"The requested horizon is {horizon / n:.0%} of the available history.",
                "recommendation": "Interpret the later part of the forecast with additional caution.",
            }
        )

    if filters_applied and len(tr) < 30:
        warnings.append(
            {
                "severity": "warning",
                "code": "small_segment",
                "message": f"The selected segment contains only {len(tr):,} transactions.",
                "recommendation": "Segment-level results are less stable; consider forecasting the overall series as well.",
            }
        )

    observed_values = merged.loc[merged["observed"], "value"].astype(float)
    summary = {
        "frequency": freq,
        "frequency_label": freq_cfg["label"],
        "target": target,
        "target_label": target_label,
        "start": to_jsonable(merged["period_start"].min()),
        "end": to_jsonable(merged["period_start"].max()),
        "periods": n,
        "observed_periods": int(merged["observed"].sum()),
        "missing_periods": int((~merged["observed"]).sum()),
        "imputed_periods": int(merged["imputed"].sum()),
        "outlier_count": len(outliers),
        "row_count_used": int(len(tr)),
        "refund_rows": refund_rows,
        "refund_treatment": refund_treatment,
        "missing_policy": missing_policy,
        "total": safe_float(observed_values.sum()),
        "mean": safe_float(observed_values.mean()),
        "median": safe_float(observed_values.median()),
        "min": safe_float(observed_values.min()),
        "max": safe_float(observed_values.max()),
        "std": safe_float(observed_values.std()),
        "filters": filters_applied,
        "season_length": freq_cfg["season_length"],
        "horizon": horizon,
    }

    dataset_summary = {
        "transactions_rows": int(len(frames["transactions"])),
        "datasets_used": ["transactions"]
        + (["products"] if product_category else [])
        + (["campaigns"] if campaign_channel else []),
    }
    summary["datasets_used"] = dataset_summary["datasets_used"]

    frame = merged[
        [
            "period_start",
            "period_label",
            "value",
            "observed",
            "transactions",
            "refunds",
            "imputed",
            "imputation",
            "is_outlier",
            "outlier_z",
        ]
        + (["quantity"] if "quantity" in merged.columns else [])
    ].copy()

    return {
        "frame": frame,
        "dates": pd.DatetimeIndex(frame["period_start"]),
        "values": frame["value"].astype(float).to_numpy(),
        "summary": summary,
        "warnings": warnings,
        "notes": notes,
        "outliers": outliers,
        "early_check": _early_warning(summary, warnings),
    }


def _early_warning(summary: dict[str, Any], warnings: list[dict[str, Any]]) -> dict[str, Any]:
    level = "ok"
    if any(w["severity"] == "warning" for w in warnings):
        level = "caution"
    if summary["missing_periods"] > summary["periods"] * 0.3:
        level = "high_risk"
    return {"level": level, "warnings": warnings}


def update_missing_policy(series: dict[str, Any]) -> dict[str, Any]:
    """Placeholder for future interactive re-imputation (kept explicit for API stability)."""
    return series
