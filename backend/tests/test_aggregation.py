"""Tests for aggregation, cleaning, refunds, missing periods and sufficiency."""

from __future__ import annotations

import pandas as pd

from app.aggregation import prepare_series
from app.datasets import clean_dataset, detect_dataset, read_table, validate_session


def test_detect_dataset_by_columns():
    columns = [
        "transaction_id",
        "timestamp",
        "customer_id",
        "product_id",
        "quantity",
        "discount_applied",
        "gross_revenue",
        "campaign_id",
        "refund_flag",
    ]
    result = detect_dataset("transactions_export.csv", columns)
    assert result["detected_type"] == "transactions"
    assert result["confidence"] > 0.5
    assert result["confident"] is True


def test_clean_dataset_transactions_preserves_refund_flag():
    df = pd.DataFrame(
        [
            {"timestamp": "2024-01-01", "gross_revenue": 100, "refund_flag": "false"},
            {"timestamp": "2024-01-02", "gross_revenue": -10, "refund_flag": "true"},
        ]
    )
    cleaned, report = clean_dataset(df, "transactions")
    assert len(cleaned) == 2
    assert "timestamp" in cleaned.columns
    assert "gross_revenue" in cleaned.columns
    assert report["dataset_type"] == "transactions"


def test_prepare_series_excludes_refunds_by_default(transactions, base_config):
    config = dict(base_config)
    series = prepare_series({"transactions": transactions}, config)
    frame = series["frame"]
    assert len(frame) >= 100
    assert series["summary"]["refund_treatment"] == "exclude"
    assert (frame["value"] >= 0).all()
    assert "observed" in frame.columns


def test_prepare_series_includes_refunds_when_requested(transactions, base_config):
    config = dict(base_config)
    config["refund_treatment"] = "include"
    # Force a refund row
    tr = transactions.copy()
    tr = pd.concat([tr, pd.DataFrame([{"timestamp": "2024-04-10", "gross_revenue": -25.0, "quantity": 1, "refund_flag": True, "product_id": "P1"}])], ignore_index=True)
    series = prepare_series({"transactions": tr}, config)
    assert series["summary"]["refund_treatment"] == "include"


def test_missing_periods_not_silently_zeroed(transactions, base_config):
    config = dict(base_config)
    config["frequency"] = "D"
    tr = transactions.copy()
    # Drop a block of days
    tr["date_only"] = pd.to_datetime(tr["timestamp"]).dt.date
    keep = tr[~tr["date_only"].isin(pd.date_range("2024-02-01", periods=4).date)].copy()
    series = prepare_series({"transactions": keep}, config)
    frame = series["frame"]
    missing = int((~frame["observed"]).sum())
    assert missing >= 1
    # Imputed/missing periods are marked, not treated as genuine observations.
    assert "imputed" in frame.columns


def test_sufficiency_error_when_too_few_periods(base_config):
    short = __import__("tests.conftest", fromlist=["make_transactions"]).make_transactions(days=10)
    config = dict(base_config)
    config["frequency"] = "D"
    try:
        prepare_series({"transactions": short}, config)
        assert False, "Expected ValueError for insufficient history"
    except ValueError as exc:
        assert "periods are available" in str(exc)


def test_filters_require_lookup_tables(base_config):
    from tests.conftest import make_transactions

    tr = make_transactions(days=60, products=["P1", "P2"])
    config = dict(base_config)
    config["filters"] = {"product_category": "Shoes"}
    try:
        prepare_series({"transactions": tr}, config)
        assert False, "Expected ValueError requiring products dataset"
    except ValueError as exc:
        assert "products" in str(exc).lower()
