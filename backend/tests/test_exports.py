"""Tests for the export builders used by the API."""

from __future__ import annotations

import io

import openpyxl

from app.exports import build_export, report_markdown


def sample_result() -> dict:
    return {
        "generated_at": "2026-01-01T00:00:00Z",
        "target": "revenue",
        "target_label": "Revenue",
        "frequency": "D",
        "frequency_label": "Daily",
        "horizon": 2,
        "history_points": 4,
        "split": {"train_len": 2, "val_len": 1, "test_len": 1, "min_train": 2, "method": "chronological"},
        "config": {"target": "revenue", "frequency": "D", "horizon": 2, "refund_treatment": "exclude", "missing_policy": "auto"},
        "best_model": {
            "key": "naive",
            "label": "Naive (last value)",
            "family": "Baseline",
            "reason": "Selected on validation WAPE.",
            "metrics": {"mae": 5.0, "rmse": 6.0, "wape": 0.1, "mape": 10.0, "mase": 0.9, "observations": 1},
        },
        "models": [
            {
                "key": "naive",
                "label": "Naive (last value)",
                "family": "Baseline",
                "status": "ok",
                "selected": True,
                "metrics": {"mae": 5.0, "rmse": 6.0, "wape": 0.1, "mape": 10.0, "mase": 0.9, "observations": 1},
                "train_metrics": {"mae": 4.0},
            },
            {
                "key": "ets",
                "label": "Exponential Smoothing (ETS)",
                "family": "Statistical",
                "status": "ok",
                "selected": False,
                "metrics": {"mae": 7.0, "rmse": 8.0, "wape": 0.14, "mape": 14.0, "mase": 1.1, "observations": 1},
            },
        ],
        "validation": {
            "dates": ["2026-01-04"],
            "actual": [50.0],
            "predictions": {"naive": [45.0], "ets": [43.0]},
            "best_key": "naive",
        },
        "test_metrics": {"mae": 4.0, "rmse": 5.0, "wape": 0.08, "mape": 8.0, "mase": 0.8, "observations": 1},
        "cross_validation": {"folds": [], "mean": None, "std": None, "note": "n/a"},
        "forecast": {
            "historical": [
                {"period_label": "2026-01-01", "date": "2026-01-01", "actual": 40.0, "observed": True, "imputed": False, "is_outlier": False},
                {"period_label": "2026-01-02", "date": "2026-01-02", "actual": 45.0, "observed": True, "imputed": False, "is_outlier": False},
            ],
            "forecast": [
                {"period_label": "2026-01-03", "date": "2026-01-03", "predicted": 50.0, "lower80": 40.0, "upper80": 60.0, "lower95": 35.0, "upper95": 65.0},
                {"period_label": "2026-01-04", "date": "2026-01-04", "predicted": 52.0, "lower80": 41.0, "upper80": 63.0, "lower95": 36.0, "upper95": 68.0},
            ],
            "total_predicted": 102.0,
            "average_per_period": 51.0,
            "intervals_note": "Intervals are estimates, not guaranteed minimums.",
            "interval_source": "approximate (residual based)",
        },
        "trend": {"direction": "increasing", "description": "Upward."},
        "seasonality": {"detected": False, "description": "None."},
        "explainability": {"drivers": ["Recent level"], "caveats": ["Short history"], "calendar_effects": {"note": "n/a"}},
        "reliability": {"level": "medium", "score": 55.0, "reasons": ["Short history"], "summary": "Directional only."},
        "warnings": [],
        "limitations": ["Only four periods of history."],
        "series_summary": {
            "periods": 4,
            "start": "2026-01-01",
            "end": "2026-01-04",
            "observed_periods": 4,
            "missing_periods": 0,
            "imputed_periods": 0,
            "row_count_used": 4,
            "refund_rows": 0,
            "outlier_count": 0,
        },
        "job_context": {
            "session_id": "ses_test",
            "preprocessing": {"notes": ["No refunds"], "filters": {}},
        },
    }


def test_forecast_csv_contains_real_forecast_values():
    data, filename, media = build_export(sample_result(), "forecast_csv")
    text = data.decode("utf-8-sig")
    assert filename.endswith(".csv")
    assert media == "text/csv"
    assert "period,date,predicted,lower_80,upper_80" in text
    assert "2026-01-03" in text
    assert "52.0" in text


def test_metrics_csv_lists_every_model():
    data, _, _ = build_export(sample_result(), "metrics_csv")
    text = data.decode("utf-8-sig")
    assert "Naive" in text
    assert "Exponential Smoothing" in text
    assert "validation_wape" in text


def test_validation_csv_has_actual_and_predictions():
    data, _, _ = build_export(sample_result(), "validation_csv")
    text = data.decode("utf-8-sig")
    assert "actual" in text
    assert "50.0" in text
    assert "45.0" in text
    assert "43.0" in text


def test_excel_workbook_has_expected_sheets():
    data, filename, media = build_export(sample_result(), "forecast_excel")
    assert filename.endswith(".xlsx")
    assert media.startswith("application/vnd.openxmlformats")
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    assert {"Forecast", "Model Metrics", "Validation", "History", "Report"} <= set(workbook.sheetnames)
    workbook.close()


def test_report_is_markdown_and_states_interval_caveat():
    text = report_markdown(sample_result())
    assert text.startswith("# Marketing Forecasting Report")
    assert "Random splitting was **not** used." in text
    assert "not guaranteed" in text.lower()
    assert "2026-01-04" in text


def test_unknown_export_kind_raises_key_error():
    try:
        build_export(sample_result(), "not_a_kind")
        assert False, "Expected KeyError"
    except KeyError:
        pass
