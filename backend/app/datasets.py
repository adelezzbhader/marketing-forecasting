"""Dataset schemas, file loading, automatic detection, cleaning and validation.

The five supported datasets are never joined into one big table. Each one is validated
on its own and metadata tables are only used either (a) for validation of identifiers or
(b) as a 1:1 lookup when a single transaction series has to be filtered/enriched.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .utils import safe_float, to_jsonable

# Canonical column aliases. Keys are canonical names used internally.
COLUMN_ALIASES: dict[str, list[str]] = {
    "transaction_id": ["transaction_id", "transactionid", "txn_id", "order_id", "invoice_id", "receipt_id"],
    "timestamp": ["timestamp", "datetime", "date_time", "transaction_date", "order_date", "event_time", "time", "date"],
    "customer_id": ["customer_id", "customerid", "client_id", "user_id", "buyer_id"],
    "product_id": ["product_id", "productid", "item_id", "sku", "sku_id"],
    "quantity": ["quantity", "qty", "units", "units_sold", "quantity_sold"],
    "discount_applied": ["discount_applied", "discount", "discount_amount", "discount_value"],
    "gross_revenue": ["gross_revenue", "revenue", "gross_sales", "sales", "sales_amount", "amount", "total_amount", "order_value"],
    "campaign_id": ["campaign_id", "campaignid", "campaign_key"],
    "refund_flag": ["refund_flag", "refunded", "is_refund", "refund", "refund_status"],
    "event_id": ["event_id", "eventid", "event_key"],
    "session_id": ["session_id", "sessionid", "visit_id"],
    "event_type": ["event_type", "event", "event_name", "action"],
    "device_type": ["device_type", "device", "device_category"],
    "traffic_source": ["traffic_source", "source", "channel_source"],
    "page_category": ["page_category", "page_type", "page"],
    "session_duration_sec": ["session_duration_sec", "session_duration", "duration_sec", "duration"],
    "experiment_group": ["experiment_group", "experiment", "ab_group", "variant"],
    "channel": ["channel", "campaign_channel", "marketing_channel"],
    "objective": ["objective", "campaign_objective"],
    "start_date": ["start_date", "campaign_start", "start"],
    "end_date": ["end_date", "campaign_end", "end"],
    "target_segment": ["target_segment", "segment", "audience"],
    "expected_uplift": ["expected_uplift", "uplift", "expected_lift"],
    "category": ["category", "product_category", "product_type"],
    "brand": ["brand", "product_brand"],
    "base_price": ["base_price", "price", "unit_price", "list_price"],
    "launch_date": ["launch_date", "release_date", "product_launch_date"],
    "is_premium": ["is_premium", "premium", "premium_flag"],
    "signup_date": ["signup_date", "signup", "registration_date", "created_at"],
    "country": ["country", "market", "region"],
    "age": ["age", "customer_age"],
    "gender": ["gender", "sex"],
    "loyalty_tier": ["loyalty_tier", "loyalty", "tier"],
    "acquisition_channel": ["acquisition_channel", "acquisition_source", "acquisition", "referral_source"],
}

DATASET_SPECS: dict[str, dict[str, Any]] = {
    "transactions": {
        "label": "Transactions",
        "description": "Historical sales, revenue, quantities and refunds.",
        "required": ["timestamp", "gross_revenue"],
        "expected": [
            "transaction_id",
            "timestamp",
            "customer_id",
            "product_id",
            "quantity",
            "discount_applied",
            "gross_revenue",
            "campaign_id",
            "refund_flag",
        ],
        "key": "transaction_id",
        "time": "timestamp",
        "signature": ["timestamp", "gross_revenue"],
    },
    "events": {
        "label": "Events",
        "description": "Customer behaviour, traffic and engagement events.",
        "required": ["timestamp", "event_type"],
        "expected": [
            "event_id",
            "timestamp",
            "customer_id",
            "session_id",
            "event_type",
            "product_id",
            "device_type",
            "traffic_source",
            "campaign_id",
            "page_category",
            "session_duration_sec",
            "experiment_group",
        ],
        "key": "event_id",
        "time": "timestamp",
        "signature": ["event_type", "session_id"],
    },
    "campaigns": {
        "label": "Campaigns",
        "description": "Campaign metadata. Expected uplift is not treated as actual performance.",
        "required": ["campaign_id", "channel"],
        "expected": [
            "campaign_id",
            "channel",
            "objective",
            "start_date",
            "end_date",
            "target_segment",
            "expected_uplift",
        ],
        "key": "campaign_id",
        "time": "start_date",
        "signature": ["channel", "expected_uplift"],
    },
    "products": {
        "label": "Products",
        "description": "Product catalogue used for category/product segmentation.",
        "required": ["product_id", "category"],
        "expected": ["product_id", "category", "brand", "base_price", "launch_date", "is_premium"],
        "key": "product_id",
        "time": "launch_date",
        "signature": ["category", "base_price"],
    },
    "customers": {
        "label": "Customers",
        "description": "Customer attributes for optional segment-level forecasting.",
        "required": ["customer_id", "signup_date"],
        "expected": [
            "customer_id",
            "signup_date",
            "country",
            "age",
            "gender",
            "loyalty_tier",
            "acquisition_channel",
        ],
        "key": "customer_id",
        "time": "signup_date",
        "signature": ["loyalty_tier", "acquisition_channel"],
    },
}

DATASET_ORDER = ["transactions", "events", "campaigns", "products", "customers"]

DATE_COLUMNS = {"timestamp", "start_date", "end_date", "launch_date", "signup_date"}
NUMERIC_COLUMNS = {
    "quantity",
    "discount_applied",
    "gross_revenue",
    "expected_uplift",
    "base_price",
    "age",
    "session_duration_sec",
    "is_premium",
    "refund_flag",
}
ID_COLUMNS = {
    "transaction_id",
    "event_id",
    "customer_id",
    "product_id",
    "session_id",
    "campaign_id",
}
TEXT_COLUMNS = {
    "event_type",
    "device_type",
    "traffic_source",
    "page_category",
    "experiment_group",
    "channel",
    "objective",
    "target_segment",
    "category",
    "brand",
    "country",
    "gender",
    "loyalty_tier",
    "acquisition_channel",
}

_NORMALIZE_RE = re.compile(r"[^a-z0-9]+")


def normalize_name(name: Any) -> str:
    value = str(name).replace("\ufeff", "").strip().lower()
    value = _NORMALIZE_RE.sub("_", value).strip("_")
    return value


def _alias_lookup() -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            lookup.setdefault(normalize_name(alias), canonical)
    for canonical in COLUMN_ALIASES:
        lookup[normalize_name(canonical)] = canonical
    return lookup


_ALIAS_LOOKUP = _alias_lookup()


def canonicalize_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Rename recognizable columns to canonical names. Returns df + warnings."""
    rename: dict[str, str] = {}
    warnings: list[str] = []
    used: set[str] = set()
    for original in df.columns:
        raw = normalize_name(original)
        canonical = _ALIAS_LOOKUP.get(raw)
        if canonical is None:
            continue
        if canonical in used:
            warnings.append(
                f"Column '{original}' maps to '{canonical}', which already exists; it was kept under its original name."
            )
            continue
        rename[original] = canonical
        used.add(canonical)
    renamed = df.rename(columns=rename)
    renamed = renamed.loc[:, [c for c in renamed.columns if not str(c).startswith("unnamed_")]]
    return renamed, warnings


def detect_dataset(filename: str, columns: list[str]) -> dict[str, Any]:
    """Score a file against each supported schema using filename + columns."""
    filename_norm = normalize_name(Path(filename).stem)
    raw_names = {normalize_name(c) for c in columns}
    canonical_names = {_ALIAS_LOOKUP.get(n, n) for n in raw_names}
    scores: list[dict[str, Any]] = []

    for dtype, spec in DATASET_SPECS.items():
        expected = spec["expected"]
        matched = sum(1 for col in expected if col in canonical_names)
        column_score = matched / max(1, len(expected))
        signature_hits = sum(1 for col in spec["signature"] if col in canonical_names)
        signature_score = signature_hits / max(1, len(spec["signature"]))
        name_score = 1.0 if dtype in filename_norm else 0.0
        required_score = sum(1 for col in spec["required"] if col in canonical_names) / len(spec["required"])
        score = 0.40 * column_score + 0.25 * signature_score + 0.25 * name_score + 0.10 * required_score
        scores.append(
            {
                "dataset_type": dtype,
                "label": spec["label"],
                "score": round(score, 4),
                "matched_columns": matched,
            }
        )

    scores.sort(key=lambda item: item["score"], reverse=True)
    top = scores[0]
    second = scores[1] if len(scores) > 1 else {"score": 0.0}
    detected = top["dataset_type"] if top["score"] >= 0.55 else None
    confident = bool(detected) and (top["score"] - second["score"]) >= 0.08
    return {
        "detected_type": detected,
        "confidence": top["score"],
        "confident": confident,
        "alternatives": scores[:3],
    }


# ---------------------------------------------------------------------------
# File reading
# ---------------------------------------------------------------------------


def _decode_sample(raw: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding), encoding
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def read_table(path: Path, nrows: int | None = None) -> pd.DataFrame:
    """Read a CSV/Excel file with encoding and delimiter detection."""
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return pd.read_excel(path, engine="openpyxl", nrows=nrows)
    if suffix == ".xls":
        raise ValueError("Legacy .xls files are not supported. Please re-save the file as .xlsx or .csv.")
    if suffix != ".csv":
        raise ValueError(f"Unsupported file type '{suffix}'.")

    raw = path.open("rb").read(131072)
    sample, encoding = _decode_sample(raw)
    delimiter = ","
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    return pd.read_csv(
        path,
        sep=delimiter,
        encoding=encoding,
        low_memory=False,
        nrows=nrows,
        skipinitialspace=True,
    )


# ---------------------------------------------------------------------------
# Cleaning helpers
# ---------------------------------------------------------------------------


def _parse_dates(series: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return series
    text = series.astype("string").str.strip()
    text = text.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA, "null": pd.NA, "NaT": pd.NA})
    dayfirst = True
    sample = text.dropna().astype(str).head(200)
    if len(sample):
        first_parts: list[int] = []
        second_parts: list[int] = []
        for value in sample:
            match = re.match(r"^\s*(\d{1,4})[/-](\d{1,2})[/-](\d{1,4})", value)
            if match:
                first_parts.append(int(match.group(1)))
                second_parts.append(int(match.group(2)))
        if first_parts and max(first_parts) <= 12 and max(second_parts) > 12:
            dayfirst = False

    # Detect an exact format on a small sample first: ``format="mixed"`` is very slow
    # on million-row event files, while an exact format is an order of magnitude faster.
    patterns = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y",
    ]
    best_pattern = None
    best_score = 0.0
    for pattern in patterns:
        try:
            parsed_sample = pd.to_datetime(sample, format=pattern, errors="coerce")
            score = float(parsed_sample.notna().mean())
            if score > best_score:
                best_score = score
                best_pattern = pattern
            if score >= 0.99:
                break
        except Exception:
            continue

    if best_pattern and best_score >= 0.8:
        parsed = pd.to_datetime(text, format=best_pattern, errors="coerce")
        if parsed.notna().mean() < 0.95:
            # Mixed/legacy values remain: parse only the failures with the slower path.
            missing = parsed.isna() & text.notna()
            if missing.any():
                parsed.loc[missing] = pd.to_datetime(text.loc[missing], format="mixed", dayfirst=dayfirst, errors="coerce")
        return parsed
    try:
        return pd.to_datetime(text, format="mixed", dayfirst=dayfirst, errors="coerce")
    except (TypeError, ValueError):
        return pd.to_datetime(text, dayfirst=dayfirst, errors="coerce")


def _parse_numeric(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    text = (
        series.astype("string")
        .str.strip()
        .str.replace(r"[\s,$£€]", "", regex=True)
        .str.replace("%", "", regex=False)
        .replace({"": pd.NA})
    )
    return pd.to_numeric(text, errors="coerce")


def _normalize_ids(series: pd.Series) -> pd.Series:
    if pd.api.types.is_integer_dtype(series):
        return series.astype("Int64").astype("string")
    if pd.api.types.is_numeric_dtype(series):
        numeric = pd.to_numeric(series, errors="coerce")
        non_null = numeric.dropna()
        if len(non_null) and bool((non_null % 1 == 0).all()):
            return numeric.astype("Int64").astype("string")
        return numeric.astype("string")
    text = series.astype("string").str.strip()
    text = text.str.replace(r"^(\d+)\.0+$", r"\1", regex=True)
    return text.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA, "null": pd.NA})


def _coerce_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    df = df.copy()
    invalid = {"timestamps": 0, "numerics": 0}
    for column in df.columns:
        if column in DATE_COLUMNS:
            original = df[column]
            parsed = _parse_dates(original)
            invalid["timestamps"] += int(original.notna().sum() - parsed.notna().sum())
            df[column] = parsed
        elif column in NUMERIC_COLUMNS:
            original = df[column]
            parsed = _parse_numeric(original)
            invalid["numerics"] += int(original.notna().sum() - parsed.notna().sum())
            df[column] = parsed
        elif column in ID_COLUMNS:
            df[column] = _normalize_ids(df[column])
        elif column in TEXT_COLUMNS:
            df[column] = df[column].astype("string").str.strip().replace({"": pd.NA})
    return df, invalid


def _flag(value: Any) -> bool:
    if pd.isna(value):
        return False
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        return float(value) == 1.0
    return str(value).strip().lower() in {"1", "true", "yes", "y", "refund", "refunded"}


def clean_dataset(df: pd.DataFrame, dataset_type: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return a cleaned working copy plus a cleaning report. The raw file is never modified."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    df, column_warnings = canonicalize_columns(df)
    df, invalid = _coerce_frame(df)
    spec = DATASET_SPECS[dataset_type]
    issues: list[dict[str, Any]] = []
    details: dict[str, Any] = {
        "dropped_rows": 0,
        "invalid_timestamps": invalid["timestamps"],
        "invalid_numeric_values": invalid["numerics"],
        "column_warnings": column_warnings,
        "duplicate_keys": 0,
        "duplicate_rows": 0,
        "key_column": spec["key"],
        "missing_key_values": 0,
    }

    # Remove fully-empty helper columns / rows that contain no usable information.
    if dataset_type == "transactions":
        if "refund_flag" in df.columns:
            df["refund_flag"] = df["refund_flag"].map(_flag)
        elif "gross_revenue" in df.columns:
            df["refund_flag"] = df["gross_revenue"].fillna(0) < 0
            issues.append(
                _issue(
                    "warning",
                    "refund_flag_inferred",
                    dataset_type,
                    "No refund flag column was found; negative revenue values were treated as refunds.",
                    "Upload a refund_flag column if refunds can be identified explicitly.",
                )
            )
        else:
            df["refund_flag"] = False

        df["_is_refund"] = df["refund_flag"].fillna(False).astype(bool)
        if "gross_revenue" in df.columns:
            df["_is_refund"] = df["_is_refund"] | (df["gross_revenue"].fillna(0) < 0)

        negative_not_refund = int(
            ((df.get("gross_revenue", pd.Series(dtype=float)) < 0) & (~df["_is_refund"])).sum()
        )
        if negative_not_refund:
            issues.append(
                _issue(
                    "warning",
                    "negative_revenue",
                    dataset_type,
                    f"{negative_not_refund:,} rows have negative revenue without a refund flag.",
                    "Check the refund flag and revenue sign convention before trusting revenue totals.",
                    negative_not_refund,
                )
            )
        nonpositive_qty = int(
            ((df.get("quantity", pd.Series(dtype=float)) <= 0) & (~df["_is_refund"])).sum()
        )
        if nonpositive_qty:
            issues.append(
                _issue(
                    "warning",
                    "nonpositive_quantity",
                    dataset_type,
                    f"{nonpositive_qty:,} non-refund rows have a quantity of zero or less.",
                    "Verify whether these are adjustments, cancellations or data-entry errors.",
                    nonpositive_qty,
                )
            )
        missing_revenue = int(df.get("gross_revenue", pd.Series(dtype=float)).isna().sum())
        if missing_revenue:
            issues.append(
                _issue(
                    "warning",
                    "missing_revenue",
                    dataset_type,
                    f"{missing_revenue:,} transactions have no revenue value.",
                    "These rows are excluded from revenue sums but can still count as transactions.",
                    missing_revenue,
                )
            )
        detail_missing = df.get("quantity", pd.Series(dtype=float)).isna().sum()
        if detail_missing:
            issues.append(
                _issue(
                    "info",
                    "missing_quantity",
                    dataset_type,
                    f"{detail_missing:,} transactions have a missing quantity.",
                    "Quantity forecasting uses the available values only.",
                    int(detail_missing),
                )
            )

    # Drop rows without a valid time dimension (they cannot be placed on a timeline).
    time_col = spec["time"]
    if time_col in df.columns:
        before = len(df)
        df = df[df[time_col].notna()].copy()
        details["dropped_rows"] += before - len(df)
        if before != len(df):
            issues.append(
                _issue(
                    "warning",
                    "invalid_timestamps_dropped",
                    dataset_type,
                    f"{before - len(df):,} rows were removed because their date/time could not be parsed.",
                    "Check the date format and timezone information in the source file.",
                    before - len(df),
                )
            )

    details["duplicate_rows"] = int(df.duplicated().sum())
    if details["duplicate_rows"]:
        issues.append(
            _issue(
                "info",
                "duplicate_rows",
                dataset_type,
                f"{details['duplicate_rows']:,} fully duplicated rows were detected.",
                "Review the source extract; duplicates are removed from the working copy for keyed datasets.",
                details["duplicate_rows"],
            )
        )

    key = spec["key"]
    if key in df.columns:
        details["missing_key_values"] = int(df[key].isna().sum())
        duplicate_keys = int(df[key].dropna().duplicated().sum())
        details["duplicate_keys"] = duplicate_keys
        if duplicate_keys:
            severity = "warning" if dataset_type != "transactions" else "warning"
            issues.append(
                _issue(
                    severity,
                    "duplicate_keys",
                    dataset_type,
                    f"{duplicate_keys:,} duplicate values were found in '{key}'.",
                    "The first occurrence is kept in the working copy. Verify whether these are true duplicates.",
                    duplicate_keys,
                )
            )
        df = df.drop_duplicates(subset=[key], keep="first").copy()
        if details["missing_key_values"]:
            issues.append(
                _issue(
                    "info",
                    "missing_key_values",
                    dataset_type,
                    f"{details['missing_key_values']:,} rows have no '{key}'.",
                    "Rows without a key are kept for time-series aggregation but cannot be joined reliably.",
                    details["missing_key_values"],
                )
            )

    if dataset_type == "campaigns":
        if {"start_date", "end_date"}.issubset(df.columns):
            bad_range = int((df["end_date"] < df["start_date"]).sum())
            if bad_range:
                issues.append(
                    _issue(
                        "warning",
                        "invalid_campaign_dates",
                        dataset_type,
                        f"{bad_range:,} campaigns end before they start.",
                        "Correct the campaign dates; those rows are excluded from campaign-window features.",
                        bad_range,
                    )
                )
        if "expected_uplift" in df.columns:
            out_of_range = int(((df["expected_uplift"] < -1) | (df["expected_uplift"] > 5)).sum())
            if out_of_range:
                issues.append(
                    _issue(
                        "warning",
                        "unusual_expected_uplift",
                        dataset_type,
                        f"{out_of_range:,} campaigns have an unusual expected_uplift value.",
                        "Remember: expected_uplift is an expectation, not measured performance.",
                        out_of_range,
                    )
                )

    if dataset_type == "products" and "base_price" in df.columns:
        bad_price = int((df["base_price"] <= 0).sum())
        if bad_price:
            issues.append(
                _issue(
                    "warning",
                    "invalid_price",
                    dataset_type,
                    f"{bad_price:,} products have a base price of zero or less.",
                    "Check the price column; these values are not used to calculate revenue.",
                    bad_price,
                )
            )

    if dataset_type == "customers" and "age" in df.columns:
        bad_age = int(((df["age"] < 13) | (df["age"] > 120)).sum())
        if bad_age:
            issues.append(
                _issue(
                    "warning",
                    "invalid_age",
                    dataset_type,
                    f"{bad_age:,} customers have an implausible age.",
                    "Review the age column. Customer-level data is never exported with forecasts.",
                    bad_age,
                )
            )

    missing_total = int(df.isna().sum().sum())
    missing_by_column = {
        str(column): int(count)
        for column, count in df.isna().sum().items()
        if int(count) > 0
    }
    missing_by_column = dict(sorted(missing_by_column.items(), key=lambda item: item[1], reverse=True)[:20])

    quality = _quality_score(df, issues, spec)
    start = end = None
    if time_col in df.columns and df[time_col].notna().any():
        start = df[time_col].min()
        end = df[time_col].max()

    report = {
        "dataset_type": dataset_type,
        "label": spec["label"],
        "rows": int(len(df)),
        "columns": int(df.shape[1] - (1 if "_is_refund" in df.columns else 0)),
        "column_names": [str(c) for c in df.columns if c != "_is_refund"],
        "missing_total": missing_total,
        "missing_by_column": missing_by_column,
        "duplicate_rows": details["duplicate_rows"],
        "duplicate_keys": details["duplicate_keys"],
        "missing_key_values": details["missing_key_values"],
        "key_column": key,
        "invalid_timestamps": details["invalid_timestamps"],
        "invalid_numeric_values": details["invalid_numeric_values"],
        "dropped_rows": details["dropped_rows"],
        "date_range": [to_jsonable(start), to_jsonable(end)] if start is not None else None,
        "quality_score": quality,
        "issues": issues,
    }
    return df.reset_index(drop=True), report


def _issue(
    severity: str,
    code: str,
    dataset: str,
    message: str,
    recommendation: str,
    count: int | None = None,
) -> dict[str, Any]:
    return {
        "severity": severity,
        "code": code,
        "dataset": dataset,
        "message": message,
        "recommendation": recommendation,
        "count": int(count) if count is not None else None,
    }


def _quality_score(df: pd.DataFrame, issues: list[dict[str, Any]], spec: dict[str, Any]) -> int:
    score = 100.0
    for issue in issues:
        if issue["severity"] == "error":
            score -= 25
        elif issue["severity"] == "warning":
            score -= 7
        else:
            score -= 1
    if len(df):
        missing_ratio = float(df.isna().sum().sum()) / max(1, df.shape[0] * max(1, df.shape[1]))
        score -= min(25.0, missing_ratio * 60)
        if spec["key"] in df.columns:
            duplicate_ratio = float(df[spec["key"]].dropna().duplicated().sum()) / max(1, len(df))
            score -= min(20.0, duplicate_ratio * 100)
    missing_required = [col for col in spec["required"] if col not in df.columns]
    score -= 15 * len(missing_required)
    return int(max(0, min(100, round(score))))


# ---------------------------------------------------------------------------
# Cross-table validation
# ---------------------------------------------------------------------------


def _id_set(df: pd.DataFrame | None, column: str) -> set[str]:
    if df is None or column not in df.columns:
        return set()
    values = df[column].dropna().astype("string")
    values = values[values.str.strip() != ""]
    return set(values.tolist())


def check_relationships(frames: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    relationships: list[dict[str, Any]] = []
    checks = [
        ("transactions", "customer_id", "customers", "customer_id", "Transaction customers found in the customer table"),
        ("transactions", "product_id", "products", "product_id", "Transaction products found in the product catalogue"),
        ("transactions", "campaign_id", "campaigns", "campaign_id", "Transaction campaigns found in the campaign table"),
        ("events", "customer_id", "customers", "customer_id", "Event customers found in the customer table"),
        ("events", "product_id", "products", "product_id", "Event products found in the product catalogue"),
        ("events", "campaign_id", "campaigns", "campaign_id", "Event campaigns found in the campaign table"),
    ]
    for source, source_col, target, target_col, label in checks:
        source_df = frames.get(source)
        target_df = frames.get(target)
        if source_df is None or target_df is None:
            continue
        if source_col not in source_df.columns or target_col not in target_df.columns:
            continue
        raw = source_df[source_col]
        values = raw.dropna().astype("string")
        if source_col == "campaign_id":
            values = values[values.str.strip().isin(["0", "0.0"]) == False]  # noqa: E712
        values = values[values.str.strip() != ""]
        total = int(len(values))
        if total == 0:
            continue
        known = _id_set(target_df, target_col)
        matched = int(values.isin(known).sum())
        coverage = matched / total
        severity = "info"
        message = f"{label}: {coverage:.1%} ({matched:,}/{total:,})."
        recommendation = "Identifiers look consistent."
        if coverage < 1.0:
            severity = "warning" if coverage < 0.95 else "info"
            recommendation = (
                f"{total - matched:,} identifiers were not found in '{target}'. "
                "Rows are still used for time-series aggregation; only segment filters need the lookup."
            )
        relationships.append(
            {
                "source": source,
                "source_column": source_col,
                "target": target,
                "target_column": target_col,
                "matched": matched,
                "total": total,
                "coverage": round(coverage, 4),
                "severity": severity,
                "message": message,
                "recommendation": recommendation,
            }
        )
    return relationships


def validate_session(
    frames: dict[str, pd.DataFrame],
    reports: dict[str, dict[str, Any]],
    assignments: dict[str, str],
) -> dict[str, Any]:
    """Overall validation result used to decide whether the session is usable."""
    global_issues: list[dict[str, Any]] = []
    present = {name for name in DATASET_ORDER if name in frames}
    duplicates: dict[str, int] = {}
    for dtype in assignments.values():
        duplicates[dtype] = duplicates.get(dtype, 0) + 1
    for dtype, count in duplicates.items():
        if count > 1:
            global_issues.append(
                _issue(
                    "error",
                    "duplicate_dataset_mapping",
                    dtype,
                    f"{count} files are mapped to the '{dtype}' dataset.",
                    "Map each file to a different dataset (or remove the extra file).",
                    count,
                )
            )

    if "transactions" not in present:
        global_issues.append(
            _issue(
                "error",
                "missing_transactions",
                "transactions",
                "The transactions dataset is required for revenue forecasting.",
                "Upload a transactions file containing at least a timestamp and gross_revenue column.",
            )
        )
    else:
        report = reports["transactions"]
        if report["rows"] < 10:
            global_issues.append(
                _issue(
                    "error",
                    "insufficient_transaction_rows",
                    "transactions",
                    f"Only {report['rows']:,} usable transaction rows were found.",
                    "Upload a longer transaction history (at least a few weeks of daily data).",
                    report["rows"],
                )
            )
        for col in DATASET_SPECS["transactions"]["required"]:
            if col not in report["column_names"]:
                global_issues.append(
                    _issue(
                        "error",
                        "missing_required_column",
                        "transactions",
                        f"Required column '{col}' is missing from transactions.",
                        "Rename the column to a recognized name or correct the dataset mapping.",
                    )
                )
        error_issues = [i for i in report["issues"] if i["severity"] == "error"]
        global_issues.extend(error_issues)

    optional_missing = [name for name in DATASET_ORDER if name not in present]
    for dtype in optional_missing:
        if dtype == "transactions":
            continue
        label = DATASET_SPECS[dtype]["label"]
        global_issues.append(
            _issue(
                "info",
                "optional_dataset_missing",
                dtype,
                f"{label} was not provided.",
                "Core revenue forecasting still works. Add this dataset to enable related filters/segments.",
            )
        )

    relationships = check_relationships(frames)
    errors = [i for i in global_issues if i["severity"] == "error"]
    warnings = [i for i in global_issues if i["severity"] == "warning"]
    infos = [i for i in global_issues if i["severity"] == "info"]
    ready = len(errors) == 0
    quality = reports.get("transactions", {}).get("quality_score", 0) if "transactions" in reports else 0

    return {
        "ready": ready,
        "datasets_present": sorted(present),
        "errors_count": len(errors),
        "warnings_count": len(warnings),
        "info_count": len(infos),
        "quality_score": quality,
        "issues": global_issues,
        "relationships": relationships,
        "datasets": reports,
    }


def dataset_report_for_frame(
    df: pd.DataFrame, dataset_type: str, filename: str, detection: dict[str, Any] | None = None
) -> dict[str, Any]:
    report = dict(df.attrs.get("report", {}))
    report["filename"] = filename
    if detection:
        report["detection"] = detection
    return report
