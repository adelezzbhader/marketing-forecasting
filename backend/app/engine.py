"""Forecasting engine.

Everything in this module operates on the aggregated series produced by
``aggregation.prepare_series``. It never sees raw customer-level rows.

Methodological guarantees
-------------------------
* Only chronological, time-aware splits are used. Random splitting is never used.
* Lag/rolling features are built only from observations before the target period.
* Multi-step validation predictions are generated recursively, exactly like a real
  future forecast (no one-step-ahead leakage).
* Baselines are always evaluated alongside the more complex models.
* Models are selected on validation performance, never on training accuracy.
* Prediction intervals are model-based when available, otherwise approximate and
  explicitly labelled as such.
"""

from __future__ import annotations

import warnings
from typing import Any, Callable

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from statsmodels.tsa.exponential_smoothing.ets import ETSModel
from statsmodels.tsa.statespace.sarimax import SARIMAX
from statsmodels.tsa.stattools import adfuller

from .config import FREQUENCIES
from .utils import safe_float, to_jsonable

ProgressFn = Callable[[str, int, str], None]


MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "naive": {
        "label": "Naive (last value)",
        "family": "Baseline",
        "description": "Repeats the last observed value. A strong, hard-to-beat reference for many business series.",
    },
    "seasonal_naive": {
        "label": "Seasonal Naive",
        "family": "Baseline",
        "description": "Repeats the value from one season ago (7 days, 52 weeks or 12 months).",
    },
    "moving_average": {
        "label": "Moving Average",
        "family": "Baseline",
        "description": "Uses the mean of the most recent observations. Smooths short-term noise.",
    },
    "ets": {
        "label": "Exponential Smoothing (ETS)",
        "family": "Statistical",
        "description": "Holt-Winters style exponential smoothing with trend and, when supported, seasonality.",
    },
    "sarima": {
        "label": "ARIMA / SARIMA",
        "family": "Statistical",
        "description": "Autoregressive integrated moving-average model with an optional seasonal component.",
    },
    "ridge": {
        "label": "Ridge Regression (lags + calendar)",
        "family": "Machine Learning",
        "description": "Regularised regression on lagged values, rolling statistics and calendar features.",
    },
    "random_forest": {
        "label": "Random Forest (lags + calendar)",
        "family": "Machine Learning",
        "description": "Tree ensemble on leakage-safe lagged values, rolling statistics and calendar features.",
    },
    "gradient_boosting": {
        "label": "Gradient Boosting (lags + calendar)",
        "family": "Machine Learning",
        "description": "Boosted trees on lagged values, rolling statistics and calendar features.",
    },
}

DEFAULT_MODELS = list(MODEL_CATALOG.keys())

LAGS = {
    "D": [1, 2, 3, 7, 14, 21],
    "W": [1, 2, 3, 4, 8, 13],
    "M": [1, 2, 3, 6, 12],
}
ROLL_WINDOWS = {
    "D": [7, 14, 28],
    "W": [4, 8, 13],
    "M": [3, 6, 12],
}
MA_WINDOW = {"D": 7, "W": 4, "M": 3}
MOVE = {"D": 1, "W": 7}


def available_models(n_points: int, freq: str) -> dict[str, dict[str, Any]]:
    """Return the catalog annotated with availability for a given history length."""
    s = FREQUENCIES[freq]["season_length"]
    out = {}
    for key, meta in MODEL_CATALOG.items():
        available = True
        reason = ""
        if key == "seasonal_naive" and n_points < s + 2:
            available = False
            reason = f"Needs at least {s + 2} periods."
        elif key in {"ets", "sarima"} and n_points < 12:
            available = False
            reason = "Needs at least 12 periods."
        elif key in {"ridge", "random_forest", "gradient_boosting"} and n_points < 24:
            available = False
            reason = "Needs at least 24 periods for lag features."
        out[key] = {**meta, "key": key, "available": available, "unavailable_reason": reason}
    return out


# ---------------------------------------------------------------------------
# Metrics and splitting
# ---------------------------------------------------------------------------


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, naive_errors: np.ndarray | None = None) -> dict[str, Any]:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.asarray(y_pred, dtype=float)
    mask = np.isfinite(y_true) & np.isfinite(y_pred)
    if mask.sum() == 0:
        return {
            "mae": None,
            "rmse": None,
            "wape": None,
            "mape": None,
            "mase": None,
            "observations": 0,
            "mape_note": "No usable out-of-sample observations.",
        }
    yt = y_true[mask]
    yp = y_pred[mask]
    mae = float(mean_absolute_error(yt, yp))
    rmse = float(np.sqrt(mean_squared_error(yt, yp)))
    denom = float(np.abs(yt).sum())
    wape = float(np.abs(yt - yp).sum() / denom) if denom > 1e-12 else None

    mape = None
    mape_note = None
    threshold = max(1e-9, 0.01 * float(np.nanmean(np.abs(yt))))
    valid = np.abs(yt) > threshold
    if valid.mean() >= 0.5:
        vals = np.abs((yt[valid] - yp[valid]) / yt[valid]) * 100
        vals = vals[np.isfinite(vals)]
        if len(vals):
            mape = float(np.mean(vals))
            if valid.mean() < 1:
                mape_note = f"MAPE calculated on {valid.mean():.0%} of periods where actual values were safely above zero."
    else:
        mape_note = "MAPE not reported: most actual values are zero or close to zero, which makes percentage errors misleading."

    mase = None
    if naive_errors is not None:
        ne = np.asarray(naive_errors, dtype=float)
        ne = ne[np.isfinite(ne)]
        if len(ne) and np.mean(np.abs(ne)) > 0:
            mase = float(mae / np.mean(np.abs(ne)))

    return {
        "mae": mae,
        "rmse": rmse,
        "wape": wape,
        "mape": mape,
        "mase": mase,
        "observations": int(mask.sum()),
        "mape_note": mape_note,
    }


def _split(n: int, freq: str, horizon: int) -> dict[str, Any]:
    s = FREQUENCIES[freq]["season_length"]
    min_train = max(12, min(2 * s + 4, max(12, n // 2)))
    if n < 18:
        min_train = 10
    # Validation must cover at least the requested horizon where possible, but never
    # consume more than a third of the history.
    val_len = min(max(horizon, int(round(n * 0.15)), 3), max(3, n // 3))
    # Keep room for a separate final test period.
    test_len = min(max(3, int(round(n * 0.12))), max(0, n - val_len - min_train))
    if test_len < 2:
        test_len = 0
    train_len = n - val_len - test_len
    if train_len < min_train:
        deficit = min_train - train_len
        val_len = max(2, val_len - deficit)
        train_len = n - val_len - test_len
    if train_len < 8:
        train_len = max(6, n - 3)
        val_len = max(1, n - train_len)
        test_len = 0
    return {
        "train_len": int(train_len),
        "val_len": int(val_len),
        "test_len": int(test_len),
        "min_train": int(min_train),
        "method": "chronological (expanding history, out-of-sample holdout)",
    }


# ---------------------------------------------------------------------------
# Leakage-safe ML features
# ---------------------------------------------------------------------------


def _feature_spec(freq: str, n: int) -> tuple[list[int], list[int]]:
    lags = [v for v in LAGS[freq] if v <= max(2, n - 3)]
    windows = [v for v in ROLL_WINDOWS[freq] if v <= max(2, n - 1)]
    if not lags:
        lags = [1]
    return lags, windows


def _calendar_features(date: pd.Timestamp) -> dict[str, float]:
    doy = date.dayofyear
    dow = date.dayofweek
    return {
        "day_of_week": float(dow),
        "month": float(date.month),
        "quarter": float(date.quarter),
        "day_of_year": float(doy),
        "week_of_year": float(date.isocalendar().week),
        "is_month_start": float(date.is_month_start),
        "is_month_end": float(date.is_month_end),
        "sin_dow": float(np.sin(2 * np.pi * dow / 7)),
        "cos_dow": float(np.cos(2 * np.pi * dow / 7)),
        "sin_doy": float(np.sin(2 * np.pi * doy / 365.25)),
        "cos_doy": float(np.cos(2 * np.pi * doy / 365.25)),
    }


def _feature_row(date: pd.Timestamp, history: np.ndarray, lags: list[int], windows: list[int]) -> dict[str, float]:
    row: dict[str, float] = {}
    n = len(history)
    for lag in lags:
        row[f"lag_{lag}"] = float(history[-lag]) if n >= lag else np.nan
    for w in windows:
        segment = history[-w:] if n >= w else history
        row[f"rolling_mean_{w}"] = float(np.nanmean(segment)) if len(segment) else np.nan
        row[f"rolling_std_{w}"] = float(np.nanstd(segment)) if len(segment) else np.nan
    if n >= 2:
        diff = float(history[-1] - history[-2])
        prev = abs(float(history[-2]))
        row["diff_1"] = diff
        row["pct_change_1"] = float(np.clip(diff / prev, -5, 5)) if prev > 1e-9 else 0.0
    else:
        row["diff_1"] = 0.0
        row["pct_change_1"] = 0.0
    row.update(_calendar_features(date))
    return row


def _feature_names(lags: list[int], windows: list[int]) -> list[str]:
    names = [f"lag_{lag}" for lag in lags]
    for w in windows:
        names += [f"rolling_mean_{w}", f"rolling_std_{w}"]
    names += ["diff_1", "pct_change_1"]
    names += list(_calendar_features(pd.Timestamp("2020-01-01")).keys())
    return names


def _training_matrix(values: np.ndarray, dates: pd.DatetimeIndex, freq: str):
    n = len(values)
    lags, windows = _feature_spec(freq, n)
    names = _feature_names(lags, windows)
    needed = max(lags + windows + [2])
    rows: list[dict[str, float]] = []
    targets: list[float] = []
    positions: list[int] = []
    for i in range(needed, n):
        history = values[:i]
        row = _feature_row(pd.Timestamp(dates[i]), history, lags, windows)
        rows.append(row)
        targets.append(float(values[i]))
        positions.append(i)
    if len(rows) < 8:
        raise ValueError("Not enough rows to build lag features for a machine-learning model.")
    X = pd.DataFrame(rows, columns=names)
    y = np.asarray(targets, dtype=float)
    return X, y, names, positions, lags, windows


def _recursive_ml_forecast(model, values: np.ndarray, dates: pd.DatetimeIndex, horizon: int, freq: str) -> np.ndarray:
    lags, windows = _feature_spec(freq, len(values))
    names = _feature_names(lags, windows)
    history = list(map(float, values))
    hist_dates = [pd.Timestamp(d) for d in dates]
    out: list[float] = []
    for _ in range(horizon):
        next_date = _next_date(hist_dates[-1], freq)
        row = _feature_row(next_date, np.asarray(history, dtype=float), lags, windows)
        frame = pd.DataFrame([row], columns=names)
        pred = float(model.predict(frame)[0])
        if not np.isfinite(pred):
            pred = float(history[-1])
        pred = max(0.0, pred)
        out.append(pred)
        history.append(pred)
        hist_dates.append(next_date)
    return np.asarray(out, dtype=float)


def _next_date(last: pd.Timestamp, freq: str) -> pd.Timestamp:
    if freq == "D":
        return last + pd.Timedelta(days=1)
    if freq == "W":
        return last + pd.Timedelta(days=7)
    return last + pd.DateOffset(months=1)


# ---------------------------------------------------------------------------
# Intervals
# ---------------------------------------------------------------------------


def _fallback_intervals(pred: np.ndarray, residuals: np.ndarray | None, values: np.ndarray):
    horizon = len(pred)
    resid = np.asarray(residuals, dtype=float) if residuals is not None else np.array([], dtype=float)
    resid = resid[np.isfinite(resid)]
    if len(resid) < 5:
        resid = np.diff(values)
        resid = resid[np.isfinite(resid)]
    scale = np.sqrt(np.arange(1, horizon + 1, dtype=float))
    if len(resid) >= 5:
        q025, q10, q90, q975 = np.quantile(resid, [0.025, 0.1, 0.9, 0.975])
        l80 = pred + q10 * scale
        u80 = pred + q90 * scale
        l95 = pred + q025 * scale
        u95 = pred + q975 * scale
    else:
        sigma = float(np.nanstd(resid)) if len(resid) else 0.0
        if not np.isfinite(sigma) or sigma == 0:
            sigma = max(1.0, float(np.nanmean(np.abs(values))) * 0.05)
        l80 = pred - 1.28 * sigma * scale
        u80 = pred + 1.28 * sigma * scale
        l95 = pred - 1.96 * sigma * scale
        u95 = pred + 1.96 * sigma * scale
    # Make sure the interval brackets the point forecast.
    l80 = np.minimum(l80, pred)
    u80 = np.maximum(u80, pred)
    l95 = np.minimum(l95, l80)
    u95 = np.maximum(u95, u80)
    return (
        np.clip(l80, 0, None),
        np.clip(u80, 0, None),
        np.clip(l95, 0, None),
        np.clip(u95, 0, None),
    )


# ---------------------------------------------------------------------------
# Individual models
# ---------------------------------------------------------------------------


def _run_baseline(key: str, values: np.ndarray, horizon: int, freq: str, residual_pool: np.ndarray | None):
    n = len(values)
    sl = FREQUENCIES[freq]["season_length"]
    if key == "naive":
        pred = np.repeat(float(values[-1]), horizon)
        fitted = np.full(n, np.nan)
        fitted[1:] = values[:-1]
        residuals = values[1:] - values[:-1]
        params = {"strategy": "last observed value"}
    elif key == "seasonal_naive":
        if n < sl + 1:
            raise ValueError(f"Seasonal naive needs at least {sl + 1} observations.")
        pred = np.array([values[n - sl + (i % sl)] for i in range(horizon)], dtype=float)
        fitted = np.full(n, np.nan)
        fitted[sl:] = values[:-sl]
        residuals = values[sl:] - values[:-sl]
        params = {"season_length": sl}
    elif key == "moving_average":
        window = max(2, min(MA_WINDOW[freq], n - 1))
        pred_value = float(np.nanmean(values[-window:]))
        pred = np.repeat(pred_value, horizon)
        fitted = np.full(n, np.nan)
        for i in range(1, n):
            start = max(0, i - window)
            fitted[i] = float(np.nanmean(values[start:i]))
        residuals = values - fitted
        params = {"window": window}
    else:
        raise ValueError(f"Unknown baseline '{key}'")
    lower80, upper80, lower95, upper95 = _fallback_intervals(
        pred, residual_pool if residual_pool is not None else residuals, values
    )
    return {
        "status": "ok",
        "pred": pred,
        "fitted": fitted,
        "lower80": lower80,
        "upper80": upper80,
        "lower95": lower95,
        "upper95": upper95,
        "params": params,
        "notes": [],
    }


def _run_ets(values: np.ndarray, horizon: int, freq: str):
    n = len(values)
    sl = FREQUENCIES[freq]["season_length"]
    seasonal_allowed = n >= 2 * sl + 1 and (freq != "W" or n >= 3 * sl)
    candidates: list[dict[str, Any]] = []
    if seasonal_allowed:
        candidates.append({"trend": "add", "seasonal": "add", "seasonal_periods": sl, "damped_trend": False})
        candidates.append({"trend": "add", "seasonal": "add", "seasonal_periods": sl, "damped_trend": True})
    candidates.append({"trend": "add", "seasonal": None, "seasonal_periods": None, "damped_trend": False})
    candidates.append({"trend": None, "seasonal": None, "seasonal_periods": None, "damped_trend": False})

    best = None
    errors: list[str] = []
    for candidate in candidates:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = ETSModel(
                    values,
                    error="add",
                    trend=candidate["trend"],
                    damped_trend=candidate["damped_trend"],
                    seasonal=candidate["seasonal"],
                    seasonal_periods=candidate["seasonal_periods"],
                    initialization_method="estimated",
                )
                fit = model.fit(disp=False, maxiter=200)
            if best is None or (np.isfinite(fit.aic) and fit.aic < best[0]):
                best = (fit.aic, candidate, model, fit)
        except Exception as exc:  # pragma: no cover - depends on data
            errors.append(str(exc)[:200])

    if best is None:
        raise ValueError("Exponential smoothing could not be fitted: " + (errors[-1] if errors else "unknown error"))
    aic, candidate, model, fit = best
    pred = np.asarray(fit.forecast(horizon), dtype=float)
    fitted = np.asarray(fit.fittedvalues, dtype=float)
    if len(fitted) != n:
        fitted = np.full(n, np.nan)
        fitted[-len(fit.fittedvalues):] = fit.fittedvalues

    lower80 = upper80 = lower95 = upper95 = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            frame80 = fit.get_prediction(start=n, end=n + horizon - 1).summary_frame(alpha=0.2)
            frame95 = fit.get_prediction(start=n, end=n + horizon - 1).summary_frame(alpha=0.05)
        lower80 = np.asarray(frame80["pi_lower"], dtype=float)
        upper80 = np.asarray(frame80["pi_upper"], dtype=float)
        lower95 = np.asarray(frame95["pi_lower"], dtype=float)
        upper95 = np.asarray(frame95["pi_upper"], dtype=float)
    except Exception:
        lower80, upper80, lower95, upper95 = _fallback_intervals(pred, values - fitted, values)

    lower80 = np.minimum(np.clip(lower80, 0, None), pred)
    upper80 = np.maximum(upper80, pred)
    lower95 = np.minimum(np.clip(lower95, 0, None), lower80)
    upper95 = np.maximum(upper95, upper80)
    params = {
        "error": "additive",
        "trend": candidate["trend"],
        "seasonal": candidate["seasonal"],
        "seasonal_periods": candidate["seasonal_periods"],
        "damped_trend": candidate["damped_trend"],
        "aic": safe_float(aic),
    }
    return {
        "status": "ok",
        "pred": pred,
        "fitted": fitted,
        "lower80": lower80,
        "upper80": upper80,
        "lower95": lower95,
        "upper95": upper95,
        "params": params,
        "notes": ["Selected by AIC among a small set of appropriate ETS configurations."],
    }


def _run_sarima(values: np.ndarray, horizon: int, freq: str):
    n = len(values)
    sl = FREQUENCIES[freq]["season_length"]
    d = 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            p_value = adfuller(values, autolag="AIC")[1]
        if np.isfinite(p_value) and p_value < 0.05:
            d = 0
    except Exception:
        d = 1
    candidates = [(1, d, 1, 0, 0, 0, 0), (0, d, 1, 0, 0, 0, 0), (1, d, 0, 0, 0, 0, 0)]
    if n >= 3 * sl:
        candidates.append((1, d, 1, 0, 1, 1, sl))
        candidates.append((0, d, 1, 0, 1, 0, sl))

    best = None
    errors: list[str] = []
    for order_p, order_d, order_q, sP, sD, sQ, s in candidates:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                model = SARIMAX(
                    values,
                    order=(order_p, order_d, order_q),
                    seasonal_order=(sP, sD, sQ, s),
                    trend="n" if order_d > 0 else "c",
                    enforce_stationarity=False,
                    enforce_invertibility=False,
                )
                fit = model.fit(disp=False, maxiter=100)
            if best is None or (np.isfinite(fit.aic) and fit.aic < best[0]):
                best = (fit.aic, model, fit, (order_p, order_d, order_q), (sP, sD, sQ, s))
        except Exception as exc:  # pragma: no cover
            errors.append(str(exc)[:200])

    if best is None:
        raise ValueError("ARIMA/SARIMA could not be fitted: " + (errors[-1] if errors else "unknown error"))
    aic, model, fit, order, seasonal_order = best
    fc = fit.get_forecast(horizon)
    pred = np.asarray(fc.predicted_mean, dtype=float)
    fitted = np.asarray(fit.fittedvalues, dtype=float)
    if len(fitted) != n:
        fitted = np.full(n, np.nan)
        fitted[-len(fit.fittedvalues):] = fit.fittedvalues

    try:
        ci80 = fc.conf_int(alpha=0.2)
        ci95 = fit.get_forecast(horizon).conf_int(alpha=0.05)
        lower80 = np.asarray(ci80.iloc[:, 0], dtype=float)
        upper80 = np.asarray(ci80.iloc[:, 1], dtype=float)
        lower95 = np.asarray(ci95.iloc[:, 0], dtype=float)
        upper95 = np.asarray(ci95.iloc[:, 1], dtype=float)
    except Exception:
        lower80, upper80, lower95, upper95 = _fallback_intervals(pred, values - fitted, values)

    lower80 = np.minimum(np.clip(lower80, 0, None), pred)
    upper80 = np.maximum(upper80, pred)
    lower95 = np.minimum(np.clip(lower95, 0, None), lower80)
    upper95 = np.maximum(upper95, upper80)
    params = {
        "order": list(order),
        "seasonal_order": list(seasonal_order),
        "differencing_selected_by_adf": d,
        "aic": safe_float(aic),
        "note": "A small set of appropriate orders was compared by AIC; a full order search was intentionally avoided.",
    }
    return {
        "status": "ok",
        "pred": pred,
        "fitted": fitted,
        "lower80": lower80,
        "upper80": upper80,
        "lower95": lower95,
        "upper95": upper95,
        "params": params,
        "notes": ["Model orders are limited and selected by AIC for stability."],
    }


def _make_ml_estimator(key: str):
    if key == "ridge":
        return Ridge(alpha=1.0, random_state=None)
    if key == "random_forest":
        # Keep a single worker. ``n_jobs=-1`` can deadlock when a forest is
        # fitted from the background training thread on Windows, which left
        # jobs stuck at this model forever.
        return RandomForestRegressor(
            n_estimators=250,
            max_depth=10,
            min_samples_leaf=2,
            random_state=42,
            n_jobs=1,
        )
    if key == "gradient_boosting":
        return GradientBoostingRegressor(
            n_estimators=180,
            max_depth=3,
            learning_rate=0.05,
            random_state=42,
        )
    raise ValueError(f"Unknown ML model '{key}'")


def _run_ml(key: str, values: np.ndarray, dates: pd.DatetimeIndex, horizon: int, freq: str, residual_pool: np.ndarray | None):
    X, y, names, positions, lags, windows = _training_matrix(values, dates, freq)
    model = _make_ml_estimator(key)
    model.fit(X, y)
    in_sample = np.asarray(model.predict(X), dtype=float)
    fitted = np.full(len(values), np.nan)
    for pos, pred in zip(positions, in_sample):
        fitted[pos] = pred
    residuals = y - in_sample
    pred = _recursive_ml_forecast(model, values, dates, horizon, freq)
    lower80, upper80, lower95, upper95 = _fallback_intervals(
        pred, residual_pool if residual_pool is not None else residuals, values
    )

    importance = None
    try:
        if hasattr(model, "feature_importances_"):
            scores = np.asarray(model.feature_importances_, dtype=float)
        elif hasattr(model, "coef_"):
            scores = np.abs(np.asarray(model.coef_, dtype=float))
        else:
            scores = None
        if scores is not None and len(scores) == len(names):
            order = np.argsort(scores)[::-1][:10]
            importance = [
                {"feature": names[i], "importance": safe_float(scores[i])}
                for i in order
                if np.isfinite(scores[i])
            ]
    except Exception:
        importance = None

    params = {"features": len(names), "lags": lags, "rolling_windows": windows}
    if key == "ridge":
        params["alpha"] = 1.0
    elif key == "random_forest":
        params.update({"n_estimators": 250, "max_depth": 10, "min_samples_leaf": 2})
    elif key == "gradient_boosting":
        params.update({"n_estimators": 180, "max_depth": 3, "learning_rate": 0.05})
    return {
        "status": "ok",
        "pred": pred,
        "fitted": fitted,
        "lower80": lower80,
        "upper80": upper80,
        "lower95": lower95,
        "upper95": upper95,
        "params": params,
        "notes": [
            "Features contain only lagged/rolling values and calendar terms; no future information is used.",
            "Multi-step predictions are generated recursively from earlier predictions.",
        ],
        "feature_importance": importance,
    }


def run_model(
    key: str,
    values: np.ndarray,
    dates: pd.DatetimeIndex,
    horizon: int,
    freq: str,
    residual_pool: np.ndarray | None = None,
) -> dict[str, Any]:
    values = np.asarray(values, dtype=float)
    if key in {"naive", "seasonal_naive", "moving_average"}:
        result = _run_baseline(key, values, horizon, freq, residual_pool)
    elif key == "ets":
        result = _run_ets(values, horizon, freq)
    elif key == "sarima":
        result = _run_sarima(values, horizon, freq)
    elif key in {"ridge", "random_forest", "gradient_boosting"}:
        result = _run_ml(key, values, dates, horizon, freq, residual_pool)
    else:
        raise ValueError(f"Unsupported model '{key}'")
    result["key"] = key
    result["label"] = MODEL_CATALOG[key]["label"]
    result["family"] = MODEL_CATALOG[key]["family"]
    result["description"] = MODEL_CATALOG[key]["description"]
    return result


# ---------------------------------------------------------------------------
# Evaluation and selection
# ---------------------------------------------------------------------------


def _rank_key(metrics: dict[str, Any]) -> tuple[float, float]:
    wape = metrics.get("wape")
    mae = metrics.get("mae")
    if wape is None:
        return (1.0, mae if mae is not None else float("inf"))
    return (0.0, float(wape)) if mae is None else (0.0, float(wape) + 1e-9 * float(mae))


def _rolling_origin_cv(
    key: str,
    values: np.ndarray,
    dates: pd.DatetimeIndex,
    freq: str,
    fold_size: int,
    min_train: int,
    progress: ProgressFn | None,
) -> dict[str, Any]:
    n = len(values)
    folds: list[dict[str, Any]] = []
    max_folds = 3
    for i in range(max_folds):
        train_end = n - (max_folds - i) * fold_size
        if train_end < min_train:
            continue
        try:
            fit = run_model(key, values[:train_end], dates[:train_end], fold_size, freq)
            actual = values[train_end:train_end + fold_size]
            metrics = compute_metrics(actual, fit["pred"][: len(actual)])
            folds.append(
                {
                    "fold": len(folds) + 1,
                    "train_periods": int(train_end),
                    "test_periods": int(len(actual)),
                    "start": to_jsonable(dates[train_end]),
                    "end": to_jsonable(dates[train_end + len(actual) - 1]),
                    "metrics": metrics,
                }
            )
        except Exception as exc:
            folds.append({"fold": len(folds) + 1, "train_periods": int(train_end), "error": str(exc)[:300]})
    if not folds:
        return {"folds": [], "mean": None, "std": None, "note": "Not enough history for rolling-origin cross-validation."}
    wapes = [f["metrics"]["wape"] for f in folds if f.get("metrics", {}).get("wape") is not None]
    maes = [f["metrics"]["mae"] for f in folds if f.get("metrics", {}).get("mae") is not None]
    mean_wape = float(np.mean(wapes)) if wapes else None
    std_wape = float(np.std(wapes)) if len(wapes) > 1 else None
    return {
        "folds": folds,
        "mean": {
            "wape": mean_wape,
            "mae": float(np.mean(maes)) if maes else None,
        },
        "std": {"wape": std_wape},
        "note": "Expanding-window rolling-origin cross-validation; each fold forecasts a block of future periods.",
    }


def train_and_evaluate(
    series: dict[str, Any],
    requested_models: list[str] | None = None,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    frame = series["frame"]
    values = np.asarray(frame["value"], dtype=float)
    dates = pd.DatetimeIndex(pd.to_datetime(frame["period_start"]))
    freq = series["summary"]["frequency"]
    horizon = int(series["summary"]["horizon"])
    n = len(values)
    s = FREQUENCIES[freq]["season_length"]

    if progress:
        progress("Preparing", 10, "Validating the aggregated time series")
    split = _split(n, freq, horizon)
    train_len = split["train_len"]
    val_len = split["val_len"]
    test_len = split["test_len"]
    train_values, train_dates = values[:train_len], dates[:train_len]
    val_values = values[train_len:train_len + val_len]
    test_values = values[train_len + val_len:] if test_len else np.array([], dtype=float)
    naive_errors = np.diff(train_values)

    if requested_models:
        if "auto" in requested_models:
            keys = [k for k, meta in available_models(n, freq).items() if meta["available"]]
        else:
            unknown = [k for k in requested_models if k not in MODEL_CATALOG]
            if unknown:
                raise ValueError("Unknown model(s): " + ", ".join(unknown))
            keys = requested_models
        # De-duplicate while preserving order
        keys = list(dict.fromkeys(keys))
    else:
        keys = [k for k, meta in available_models(n, freq).items() if meta["available"]]

    availability = available_models(n, freq)
    model_results: list[dict[str, Any]] = []
    validation_predictions: dict[str, list[float | None]] = {}
    internal: dict[str, dict[str, Any]] = {}

    for index, key in enumerate(keys):
        meta = MODEL_CATALOG[key]
        if not availability[key]["available"]:
            model_results.append(
                {
                    "key": key,
                    "label": meta["label"],
                    "family": meta["family"],
                    "status": "skipped",
                    "reason": availability[key]["unavailable_reason"],
                    "description": meta["description"],
                }
            )
            continue
        pct = 15 + int(55 * index / max(1, len(keys)))
        if progress:
            progress("Training models", pct, f"Training {meta['label']}")
        try:
            fit = run_model(key, train_values, train_dates, val_len, freq)
            val_metrics = compute_metrics(val_values, fit["pred"][:val_len], naive_errors)
            train_metrics = compute_metrics(train_values, fit["fitted"]) if fit.get("fitted") is not None else None
            result = {
                "key": key,
                "label": meta["label"],
                "family": meta["family"],
                "status": "ok",
                "description": meta["description"],
                "metrics": val_metrics,
                "train_metrics": train_metrics,
                "params": fit.get("params"),
                "notes": fit.get("notes", []),
                "feature_importance": fit.get("feature_importance"),
            }
            model_results.append(result)
            validation_predictions[key] = [safe_float(v) for v in fit["pred"][:val_len]]
            internal[key] = fit
        except Exception as exc:
            model_results.append(
                {
                    "key": key,
                    "label": meta["label"],
                    "family": meta["family"],
                    "status": "failed",
                    "reason": str(exc)[:400],
                    "description": meta["description"],
                }
            )

    ok = [m for m in model_results if m["status"] == "ok"]
    if not ok:
        raise ValueError("No candidate model could be fitted successfully. Try a longer history or a different frequency.")

    if progress:
        progress("Selecting model", 72, "Comparing validation performance against baselines")
    best = min(ok, key=lambda m: _rank_key(m["metrics"]))
    best_baseline = min(
        (m for m in ok if m["family"] == "Baseline"),
        key=lambda m: _rank_key(m["metrics"]),
        default=None,
    )
    selection_note = ""
    if best_baseline is not None and best["family"] != "Baseline":
        b_wape = best_baseline["metrics"].get("wape")
        b_mae = best_baseline["metrics"].get("mae")
        best_wape = best["metrics"].get("wape")
        best_mae = best["metrics"].get("mae")
        improvement = None
        if b_wape is not None and best_wape is not None and b_wape > 0:
            improvement = (b_wape - best_wape) / b_wape
        elif b_mae is not None and best_mae is not None and b_mae > 0:
            improvement = (b_mae - best_mae) / b_mae
        if improvement is not None and improvement < 0.005:
            selection_note = (
                f"{best['label']} was effectively tied with the best baseline "
                f"({best_baseline['label']}), so the simpler baseline was preferred."
            )
            best = best_baseline
        else:
            if improvement is not None:
                selection_note = (
                    f"{best['label']} achieved the best validation WAPE and improved on the best baseline "
                    f"({best_baseline['label']}) by {improvement:.1%}."
                )
            else:
                selection_note = f"{best['label']} achieved the best validation performance."
    else:
        selection_note = f"{best['label']} achieved the best validation performance."

    # Overfitting / poor performance diagnostics
    warnings_list = list(series.get("warnings", []))
    best_metrics = best["metrics"]
    if best.get("train_metrics") and best["train_metrics"].get("wape") is not None and best_metrics.get("wape") is not None:
        train_wape = best["train_metrics"]["wape"]
        val_wape = best_metrics["wape"]
        if val_wape > 0.05 and train_wape < 0.45 * val_wape:
            warnings_list.append(
                {
                    "severity": "warning",
                    "code": "overfitting",
                    "message": f"Training error (WAPE {train_wape:.1%}) is much lower than validation error (WAPE {val_wape:.1%}).",
                    "recommendation": "The selected model may be overfitting. Interpret its forecast cautiously and consider a simpler model.",
                }
            )
    if best_metrics.get("wape") is not None:
        if best_metrics["wape"] > 1.0:
            warnings_list.append(
                {
                    "severity": "warning",
                    "code": "very_poor_validation",
                    "message": f"Validation WAPE is {best_metrics['wape']:.1%}; forecasts are likely unreliable.",
                    "recommendation": "Do not rely on this forecast for decisions without more history or better explanatory data.",
                }
            )
        elif best_metrics["wape"] > 0.5:
            warnings_list.append(
                {
                    "severity": "warning",
                    "code": "poor_validation",
                    "message": f"Validation WAPE is {best_metrics['wape']:.1%}, which indicates high forecast error.",
                    "recommendation": "Treat point forecasts as directional and rely on prediction intervals where possible.",
                }
            )

    if best["key"] == best_baseline["key"] if best_baseline else False:
        warnings_list.append(
            {
                "severity": "info",
                "code": "baseline_selected",
                "message": "A simple baseline was selected instead of a more complex model.",
                "recommendation": "This is a legitimate outcome: if complex models do not improve out-of-sample accuracy, the simpler forecast is safer.",
            }
        )

    # Rolling-origin CV for the selected model
    if progress:
        progress("Cross-validating", 78, "Running expanding-window time-series cross-validation")
    fold_size = max(2, min(val_len, max(2, n // 5)))
    cv = _rolling_origin_cv(best["key"], values, dates, freq, fold_size, split["min_train"], progress)
    if cv.get("std", {}).get("wape") is not None and cv["mean"]["wape"] not in (None, 0):
        cv_ratio = cv["std"]["wape"] / cv["mean"]["wape"] if cv["mean"]["wape"] else None
        if cv_ratio is not None and cv_ratio > 0.35:
            warnings_list.append(
                {
                    "severity": "warning",
                    "code": "unstable_cv",
                    "message": f"Rolling-origin validation error is unstable across folds (coefficient of variation {cv_ratio:.0%}).",
                    "recommendation": "Model performance depends strongly on the evaluation window; use the forecast with caution.",
                }
            )

    # Test metrics for the selected model (fit on train+val, test the untouched tail)
    test_metrics = None
    if test_len >= 2:
        if progress:
            progress("Holdout test", 84, "Evaluating the selected model on the untouched final period")
        try:
            test_fit = run_model(
                best["key"],
                values[: train_len + val_len],
                dates[: train_len + val_len],
                test_len,
                freq,
            )
            test_metrics = compute_metrics(test_values, test_fit["pred"][:test_len], naive_errors)
        except Exception:
            test_metrics = None

    # Final retrain on all available history
    if progress:
        progress("Generating forecast", 88, "Retraining the selected model on the full history")
    residual_pool = None
    if best["key"] in validation_predictions:
        val_pred = np.asarray(validation_predictions[best["key"]], dtype=float)
        residual_pool = val_values - val_pred
    final_fit = run_model(best["key"], values, dates, horizon, freq, residual_pool=residual_pool)

    forecast_values = np.asarray(final_fit["pred"], dtype=float)
    forecast_values = np.clip(np.where(np.isfinite(forecast_values), forecast_values, np.nanmean(values)), 0, None)
    lower80 = np.asarray(final_fit["lower80"], dtype=float)
    upper80 = np.asarray(final_fit["upper80"], dtype=float)
    lower95 = np.asarray(final_fit["lower95"], dtype=float)
    upper95 = np.asarray(final_fit["upper95"], dtype=float)

    future_dates = []
    last_date = pd.Timestamp(dates[-1])
    for i in range(horizon):
        d = last_date
        for _ in range(i + 1):
            d = _next_date(d, freq)
        future_dates.append(pd.Timestamp(d))

    history_rows = []
    for i in range(n):
        history_rows.append(
            {
                "date": to_jsonable(dates[i]),
                "period_label": _period_label(dates[i], freq),
                "actual": safe_float(values[i]),
                "predicted": None,
                "lower80": None,
                "upper80": None,
                "lower95": None,
                "upper95": None,
                "type": "historical",
                "observed": bool(frame.iloc[i]["observed"]),
                "imputed": bool(frame.iloc[i]["imputed"]),
                "is_outlier": bool(frame.iloc[i]["is_outlier"]),
            }
        )
    forecast_rows = []
    for i, date in enumerate(future_dates):
        forecast_rows.append(
            {
                "date": to_jsonable(date),
                "period_label": _period_label(date, freq),
                "actual": None,
                "predicted": safe_float(forecast_values[i]),
                "lower80": safe_float(lower80[i]),
                "upper80": safe_float(upper80[i]),
                "lower95": safe_float(lower95[i]),
                "upper95": safe_float(upper95[i]),
                "type": "forecast",
            }
        )

    total_predicted = float(np.nansum(forecast_values))
    average_predicted = total_predicted / horizon if horizon else None
    trend = _trend_summary(values)
    seasonality = _seasonality_summary(values, freq, s)
    explanation = _explain(best, final_fit, values, dates, freq, s, trend, seasonality)

    reliability = _reliability(best_metrics, warnings_list, n, horizon, series["summary"]["missing_periods"])
    if test_metrics and test_metrics.get("wape") is not None and best_metrics.get("wape") is not None:
        if test_metrics["wape"] > max(0.25, best_metrics["wape"] * 1.5):
            warnings_list.append(
                {
                    "severity": "warning",
                    "code": "test_performance_worse",
                    "message": f"Performance on the untouched final period (WAPE {test_metrics['wape']:.1%}) is worse than validation (WAPE {best_metrics['wape']:.1%}).",
                    "recommendation": "This is evidence of instability over time. The forecast may be less reliable than validation alone suggests.",
                }
            )
            reliability = _reliability(best_metrics, warnings_list, n, horizon, series["summary"]["missing_periods"])

    # Attach final model details to the selected result.
    for model in model_results:
        if model["key"] == best["key"]:
            model["selected"] = True
            model["selection_reason"] = selection_note
            model["final_params"] = final_fit.get("params")
            model["final_notes"] = final_fit.get("notes", [])
            if final_fit.get("feature_importance"):
                model["feature_importance"] = final_fit["feature_importance"]

    if progress:
        progress("Finalizing", 96, "Building forecast table, intervals and diagnostics")

    return {
        "generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
        "target": series["summary"]["target"],
        "target_label": series["summary"]["target_label"],
        "frequency": freq,
        "frequency_label": FREQUENCIES[freq]["label"],
        "horizon": horizon,
        "history_points": n,
        "split": split,
        "evaluation": {
            "method": "Chronological train / validation / test split + expanding-window rolling-origin cross-validation.",
            "random_split_used": False,
            "test_note": "The final test block was kept untouched during model selection.",
        },
        "models": model_results,
        "best_model": {
            "key": best["key"],
            "label": best["label"],
            "family": best["family"],
            "reason": selection_note,
            "metrics": best_metrics,
            "train_metrics": best.get("train_metrics"),
            "params": final_fit.get("params"),
            "feature_importance": final_fit.get("feature_importance"),
        },
        "baseline_model": best_baseline,
        "validation": {
            "dates": [to_jsonable(d) for d in dates[train_len:train_len + val_len]],
            "actual": [safe_float(v) for v in val_values],
            "predictions": validation_predictions,
            "best_key": best["key"],
        },
        "test_metrics": test_metrics,
        "cross_validation": cv,
        "forecast": {
            "historical": history_rows,
            "forecast": forecast_rows,
            "total_predicted": safe_float(total_predicted),
            "average_per_period": safe_float(average_predicted),
            "intervals_note": "Intervals are estimates of uncertainty, not guaranteed minimum or maximum values.",
            "interval_source": "model-based" if best["key"] in {"ets", "sarima"} else "approximate (residual based)",
        },
        "trend": trend,
        "seasonality": seasonality,
        "explainability": explanation,
        "reliability": reliability,
        "warnings": warnings_list,
        "series_summary": series["summary"],
        "preprocessing_notes": series.get("notes", []),
        "outliers": series.get("outliers", []),
    }


def _period_label(date: pd.Timestamp, freq: str) -> str:
    if freq == "D":
        return date.strftime("%Y-%m-%d")
    if freq == "W":
        start = date.normalize()
        end = start + pd.Timedelta(days=6)
        return f"{start:%Y-%m-%d} – {end:%Y-%m-%d}"
    return date.strftime("%Y-%m")


def _trend_summary(values: np.ndarray) -> dict[str, Any]:
    if len(values) < 4:
        return {"direction": "unknown", "description": "Insufficient history to estimate a trend."}
    x = np.arange(len(values), dtype=float)
    mask = np.isfinite(values)
    if mask.sum() < 4:
        return {"direction": "unknown", "description": "Insufficient valid observations to estimate a trend."}
    slope, intercept, r, p, se = stats.linregress(x[mask], values[mask])
    mean_value = float(np.nanmean(values))
    pct_per_period = (slope / abs(mean_value) * 100) if mean_value else None
    threshold = 0.002 * max(1.0, abs(mean_value))
    direction = "increasing" if slope > threshold else "decreasing" if slope < -threshold else "stable/mixed"
    return {
        "direction": direction,
        "slope_per_period": safe_float(slope),
        "percent_change_per_period": safe_float(pct_per_period),
        "r_squared": safe_float(r * r),
        "description": f"Linear trend is approximately {direction} (slope {slope:.3g} per period, R² {r * r:.2f}).",
    }


def _seasonality_summary(values: np.ndarray, freq: str, sl: int) -> dict[str, Any]:
    if len(values) < sl * 2:
        return {"detected": False, "description": "Not enough history for a reliable seasonal estimate."}
    try:
        centered = values - np.nanmean(values)
        denom = np.nansum(centered * centered)
        if denom == 0:
            return {"detected": False, "description": "The series is nearly constant; no seasonality is detectable."}
        acf = float(np.nansum(centered[:-sl] * centered[sl:]) / denom)
        detected = abs(acf) > 0.3
        return {
            "detected": bool(detected),
            "lag": sl,
            "acf": safe_float(acf),
            "description": f"Autocorrelation at the seasonal lag ({sl}) is {acf:.2f}. "
            + ("A seasonal pattern is plausible." if detected else "No strong seasonal pattern was detected."),
        }
    except Exception:
        return {"detected": False, "description": "Seasonality could not be estimated."}


def _explain(best: dict[str, Any], final_fit: dict[str, Any], values: np.ndarray, dates: pd.DatetimeIndex, freq: str, sl: int, trend: dict[str, Any], seasonality: dict[str, Any]) -> dict[str, Any]:
    drivers: list[str] = []
    if trend.get("description"):
        drivers.append(trend["description"])
    if seasonality.get("description"):
        drivers.append(seasonality["description"])
    importance = final_fit.get("feature_importance") or []
    for item in importance[:4]:
        drivers.append(f"{item['feature']} is among the most influential model features (importance {item['importance']:.3f}).")
    if len(values) >= 7:
        recent = float(np.nanmean(values[-min(len(values), 7):]))
        overall = float(np.nanmean(values))
        if overall != 0:
            change = (recent - overall) / abs(overall)
            drivers.append(f"The most recent level is {change:+.1%} relative to the historical average.")
    if not drivers:
        drivers.append("No strong structural pattern was identified; the forecast mainly reflects the recent level.")

    caveats = [
        "Actual historical values, model forecasts and prediction intervals are distinct and shown separately.",
        "Explanations are statistical hypotheses, not proof of causation.",
        "No campaign information from the future was used as a predictor.",
        "expected_uplift is a campaign planning assumption, not measured performance.",
        "Intervals are uncertainty estimates, not guaranteed minimum or maximum values.",
    ]
    return {
        "drivers": drivers,
        "caveats": caveats,
        "calendar_effects": _calendar_effects(values, dates, freq),
        "feature_importance": importance,
        "model": {
            "key": best["key"],
            "label": best["label"],
            "params": final_fit.get("params"),
        },
    }


def _calendar_effects(values: np.ndarray, dates: pd.DatetimeIndex, freq: str) -> dict[str, Any]:
    if len(values) != len(dates):
        return {"note": "Calendar effects could not be aligned to the series."}
    if len(values) < 21:
        return {"note": "Not enough history to estimate calendar effects."}
    try:
        frame = pd.DataFrame({"value": values, "date": dates})
        if freq == "D":
            frame["group"] = frame["date"].dt.day_name()
            order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        else:
            frame["group"] = frame["date"].dt.month_name()
            order = list(dict.fromkeys(frame["date"].dt.month_name()))
        means = frame.groupby("group")["value"].mean()
        overall = float(np.nanmean(values))
        if overall == 0 or len(means) < 2:
            return {"note": "Calendar effects are negligible or cannot be estimated."}
        deviations = ((means - overall) / abs(overall) * 100).sort_values()
        items = [
            {"period": str(label), "average": safe_float(means[label]), "deviation_pct": safe_float(dev)}
            for label, dev in deviations.items()
        ]
        strongest = items[:2] + items[-2:]
        return {
            "detected": bool(abs(deviations.iloc[-1]) > 10 or abs(deviations.iloc[0]) > 10),
            "note": "Descriptive average by calendar period. This is association, not proof that the calendar drives revenue.",
            "strongest_periods": strongest,
        }
    except Exception:
        return {"note": "Calendar effects could not be estimated."}


def _reliability(metrics: dict[str, Any], warnings_list: list[dict[str, Any]], n: int, horizon: int, missing: int) -> dict[str, Any]:
    score = 100.0
    reasons: list[str] = []
    wape = metrics.get("wape")
    if wape is not None:
        score -= min(65.0, wape * 100)
        reasons.append(f"Validation WAPE is {wape:.1%}.")
    else:
        score -= 15
        reasons.append("WAPE could not be calculated because actual values are zero.")
    if horizon > n * 0.25:
        score -= 12
        reasons.append("The forecast horizon is long relative to the available history.")
    if missing:
        score -= min(15.0, missing / max(1, n) * 50)
        reasons.append(f"{missing} periods had no observed transactions and were imputed for modelling.")
    severe = [w for w in warnings_list if w.get("code") in {"very_poor_validation", "overfitting", "unstable_cv", "test_performance_worse"}]
    if severe:
        score -= 15
        reasons.append("One or more stability/performance warnings apply.")
    score = max(0.0, min(100.0, score))
    level = "high" if score >= 70 else "medium" if score >= 45 else "low"
    return {
        "level": level,
        "score": round(score, 1),
        "reasons": reasons,
        "summary": {
            "high": "Validation performance and data volume support using this forecast, while acknowledging uncertainty.",
            "medium": "The forecast is usable as a directional estimate, but uncertainty is material.",
            "low": "The forecast should not be treated as reliable for decisions without more data or a better model.",
        }[level],
    }
