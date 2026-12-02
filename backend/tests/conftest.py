"""Shared pytest fixtures for the forecasting backend tests."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def make_transactions(
    days: int = 120,
    *,
    start: str = "2024-01-01",
    missing_days: set[int] | None = None,
    refunds: bool = False,
    products: list[str] | None = None,
) -> pd.DataFrame:
    """Synthetic transactions with weekly seasonality and a stable base level."""
    rng = np.random.default_rng(7)
    dates = pd.date_range(start=start, periods=days, freq="D")
    rows: list[dict[str, object]] = []
    product_ids = products or ["P1"]
    for index, date in enumerate(dates):
        if missing_days and index in missing_days:
            continue
        weekday = date.weekday()
        seasonal = 1.35 if weekday in (4, 5) else 1.0
        for offset, product_id in enumerate(product_ids):
            revenue = round((90 + 0.35 * index + offset * 11) * seasonal + float(rng.normal(0, 4)), 2)
            rows.append(
                {
                    "timestamp": date,
                    "gross_revenue": max(5.0, revenue),
                    "quantity": 2,
                    "refund_flag": False,
                    "product_id": product_id,
                    "campaign_id": "C1",
                }
            )
    frame = pd.DataFrame(rows)
    if refunds:
        refund_row = {
            "timestamp": pd.Timestamp(start) + pd.Timedelta(days=3),
            "gross_revenue": -50.0,
            "quantity": 1,
            "refund_flag": True,
            "product_id": product_ids[0] if products else "P1",
            "campaign_id": "C1",
        }
        frame = pd.concat([frame, pd.DataFrame([refund_row])], ignore_index=True)
    return frame


@pytest.fixture
def base_config() -> dict[str, object]:
    return {
        "target": "revenue",
        "frequency": "D",
        "horizon": 14,
        "models": ["auto"],
        "refund_treatment": "exclude",
        "missing_policy": "auto",
        "filters": {},
        "use_auto_selection": True,
    }


@pytest.fixture
def transactions() -> pd.DataFrame:
    return make_transactions()
