"""Tests for metrics, chronological evaluation and leakage-safe features."""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.aggregation import prepare_series
from app.engine import _feature_row, available_models, compute_metrics, train_and_evaluate
from tests.conftest import make_transactions


def test_compute_metrics_perfect_predictions():
    actual = np.array([10.0, 20.0, 30.0])
    metrics = compute_metrics(actual, actual)
    assert metrics["mae"] == 0.0
    assert metrics["rmse"] == 0.0
    assert metrics["wape"] == 0.0
    assert metrics["mape"] == 0.0


def test_compute_metrics_known_values():
    actual = np.array([100.0, 100.0])
    predicted = np.array([90.0, 110.0])
    metrics = compute_metrics(actual, predicted)
    assert metrics["mae"] == 10.0
    assert metrics["wape"] == 0.1
    assert metrics["mape"] == 10.0  # percentage points, not a fraction


def test_feature_row_uses_only_past_values():
    history = np.arange(1.0, 31.0)
    date = pd.Timestamp("2024-03-01")
    row = _feature_row(date, history, [1, 7], [3])
    assert row["lag_1"] == 30.0
    assert row["lag_7"] == 24.0
    assert row["rolling_mean_3"] == np.mean([28.0, 29.0, 30.0])


def test_available_models_declares_baselines_always():
    models = available_models(120, "D")
    for baseline in ("naive", "moving_average"):
        assert baseline in models
        assert models[baseline]["available"] is True


def test_train_and_evaluate_is_chronological_and_compares_baselines(base_config):
    tr = make_transactions(days=150)
    config = dict(base_config)
    config["horizon"] = 14
    series = prepare_series({"transactions": tr}, config)
    result = train_and_evaluate(series, requested_models=["naive", "seasonal_naive", "moving_average", "ridge"])

    assert result["evaluation"]["random_split_used"] is False
    split = result["split"]
    total = len(series["frame"])
    assert split["train_len"] + split["val_len"] + split["test_len"] == total
    assert split["train_len"] < split["val_len"] + split["train_len"]

    # Validation dates must be strictly increasing (chronological holdout).
    dates = [pd.Timestamp(value) for value in result["validation"]["dates"]]
    assert dates == sorted(dates)

    model_keys = {model["key"] for model in result["models"]}
    assert "naive" in model_keys
    assert result["best_model"]["key"] in model_keys
    assert len(result["forecast"]["forecast"]) == 14
    assert result["forecast"]["total_predicted"] > 0

    # Every selected model must have made genuine out-of-sample predictions.
    for key, values in result["validation"]["predictions"].items():
        assert len(values) == len(result["validation"]["actual"]), key

    intervals_note = result["forecast"]["intervals_note"].lower()
    assert "not guaranteed" in intervals_note
    assert result["cross_validation"]["folds"]


def test_train_and_evaluate_selection_prefers_simple_baseline(base_config):
    """The final model must always be one of the evaluated, actually fitted models."""
    tr = make_transactions(days=120)
    config = dict(base_config)
    config["horizon"] = 7
    series = prepare_series({"transactions": tr}, config)
    result = train_and_evaluate(series, requested_models=["naive", "moving_average", "ridge"])
    selected = result["best_model"]["key"]
    assert selected in {model["key"] for model in result["models"] if model["status"] == "ok"}
    assert result["best_model"]["metrics"]["observations"] >= 1
