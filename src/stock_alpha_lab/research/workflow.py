"""Reproducible, offline price-factor research on a local CSV snapshot."""

from __future__ import annotations

import hashlib
import json
import platform
from datetime import datetime, timezone
from importlib.metadata import version
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from statsmodels.stats.sandwich_covariance import cov_hac
from statsmodels.regression.linear_model import OLS

from stock_alpha_lab.factors.price_factors import compute_price_factors
from stock_alpha_lab.research.forward_returns import compute_forward_returns
from stock_alpha_lab.research.ic_analysis import run_ic_analysis
from stock_alpha_lab.research.quantile_analysis import run_quantile_analysis

DEFAULT_FACTORS = ("momentum_20d", "momentum_60d", "volatility_60d")


def validate_prices(prices: pd.DataFrame) -> pd.DataFrame:
    """Reject ambiguous keys and invalid observations rather than filling them."""
    required = {"date", "ticker", "adj_close", "volume"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"Missing price columns: {sorted(missing)}")
    if prices.empty:
        raise ValueError("Price input is empty.")
    frame = prices.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="raise")
    if frame["date"].dt.tz is not None:
        raise ValueError("Use timezone-naive local session dates.")
    if frame["date"].isna().any():
        raise ValueError("Missing session date.")
    if not frame["date"].eq(frame["date"].dt.normalize()).all():
        raise ValueError("Use session dates, not intraday timestamps.")
    frame["ticker"] = frame["ticker"].astype("string").str.strip().str.upper()
    if frame["ticker"].isna().any() or frame["ticker"].eq("").any():
        raise ValueError("Missing ticker.")
    if frame.duplicated(["date", "ticker"]).any():
        raise ValueError("Duplicate date/ticker observations.")
    for column in ("adj_close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="raise")
        values = frame[column].to_numpy(dtype=float, na_value=np.nan)
        if not np.isfinite(values).all():
            raise ValueError(f"Non-finite {column} values.")
    if frame["adj_close"].le(0).any() or frame["volume"].lt(0).any():
        raise ValueError("Prices must be positive and volume nonnegative.")
    return frame.sort_values(["ticker", "date"]).reset_index(drop=True)


def label_end_dates(prices: pd.DataFrame, horizon: int) -> pd.DataFrame:
    """Return the actual observation date when each forward label is known."""
    if horizon < 1:
        raise ValueError("horizon must be positive.")
    frame = prices[["date", "ticker"]].sort_values(["ticker", "date"]).copy()
    frame["label_end_date"] = frame.groupby("ticker")["date"].shift(-horizon)
    return frame


def purged_holdout(
    data: pd.DataFrame, test_start: str | pd.Timestamp
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Exclude train rows whose future label reaches the holdout period."""
    boundary = pd.Timestamp(test_start)
    if pd.isna(boundary) or boundary.tz is not None:
        raise ValueError("test_start must be a timezone-naive date.")
    date = pd.to_datetime(data["date"], errors="raise")
    end = pd.to_datetime(data["label_end_date"], errors="raise")
    if (end.notna() & end.le(date)).any():
        raise ValueError("Label end must be strictly after observation date.")
    train = data.loc[date.lt(boundary) & end.lt(boundary)].copy()
    test = data.loc[date.ge(boundary) & end.notna()].copy()
    return train, test


def hac_summary(
    observations: pd.DataFrame, value_column: str, prefix: str
) -> pd.DataFrame:
    """Estimate intercept-only HAC diagnostics by factor and horizon."""
    rows = []
    for (factor, horizon), group in observations.groupby(
        ["factor_name", "horizon"], sort=True
    ):
        values = group.sort_values("date")[value_column].dropna().to_numpy()
        lag = int(horizon) - 1
        se = np.nan
        t_stat = np.nan
        if len(values) > max(2, lag + 1) and np.std(values) > 0:
            fit = OLS(values, np.ones((len(values), 1))).fit()
            covariance = cov_hac(fit, nlags=lag)
            variance = float(covariance[0, 0])
            if variance > 0:
                se = np.sqrt(variance)
                t_stat = float(values.mean() / se)
        rows.append({
            "factor_name": factor,
            "horizon": horizon,
            f"{prefix}_hac_lag": lag,
            f"{prefix}_hac_se": se,
            f"{prefix}_hac_t_stat": t_stat,
        })
    columns = [
        "factor_name", "horizon", f"{prefix}_hac_lag",
        f"{prefix}_hac_se", f"{prefix}_hac_t_stat",
    ]
    return pd.DataFrame(rows, columns=columns)


def _holdout_model(
    factors: pd.DataFrame,
    labels: pd.DataFrame,
    prices: pd.DataFrame,
    factor_names: list[str],
    horizon: int,
    test_start: str,
) -> tuple[pd.DataFrame, dict]:
    ends = label_end_dates(prices, horizon)
    labels = labels.loc[labels["horizon"].eq(horizon)]
    frame = factors.merge(labels, on=["date", "ticker"], validate="one_to_one")
    frame = frame.merge(ends, on=["date", "ticker"], validate="one_to_one")
    frame = frame.dropna(subset=[*factor_names, "forward_return"])
    train, test = purged_holdout(frame, test_start)
    if len(train) < 30 or len(test) < 2:
        raise ValueError("Holdout needs at least 30 train rows and 2 test rows.")
    model = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
    model.fit(train[factor_names], train["forward_return"])
    predictions = model.predict(test[factor_names])
    baseline = float(train["forward_return"].mean())
    actual = test["forward_return"].to_numpy()
    output = test[["date", "ticker", "label_end_date", "forward_return"]].copy()
    output["prediction"] = predictions
    output["train_mean_baseline"] = baseline
    return output, {
        "horizon": horizon,
        "test_start": test_start,
        "train_rows": len(train),
        "test_rows": len(test),
        "purged_rows": int(
            ((frame["date"] < pd.Timestamp(test_start))
             & (frame["label_end_date"] >= pd.Timestamp(test_start))).sum()
        ),
        "last_train_label_end": train["label_end_date"].max().isoformat(),
        "first_test_date": test["date"].min().isoformat(),
        "ridge_alpha": 1.0,
        "rmse": float(np.sqrt(np.mean((actual - predictions) ** 2))),
        "baseline_rmse": float(np.sqrt(np.mean((actual - baseline) ** 2))),
    }


def run_factor_study(
    prices_path: str | Path,
    output_dir: str | Path,
    *,
    factor_names: list[str] | None = None,
    horizons: list[int] | None = None,
    n_quantiles: int = 5,
    min_obs: int = 10,
    test_start: str | None = None,
    model_horizon: int = 20,
) -> Path:
    """Run a factor study, optionally with a purged chronological Ridge holdout."""
    names = list(dict.fromkeys(DEFAULT_FACTORS if factor_names is None
                               else factor_names))
    periods = list(dict.fromkeys([5, 20, 60] if horizons is None else horizons))
    if not names or not periods or any(h < 1 for h in periods):
        raise ValueError("Specify factors and positive horizons.")
    if n_quantiles < 2 or min_obs < n_quantiles:
        raise ValueError("Require min_obs >= n_quantiles >= 2.")
    if test_start is not None and model_horizon not in periods:
        raise ValueError("model_horizon must be one of horizons.")

    source = Path(prices_path)
    output = Path(output_dir)
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    payload = source.read_bytes()
    prices = validate_prices(pd.read_csv(BytesIO(payload), dtype={"ticker": "string"}))
    wide = compute_price_factors(prices)
    allowed = set(wide.columns) - {"date", "ticker"}
    if not set(names) <= allowed:
        raise ValueError(f"Unknown factors: {sorted(set(names) - allowed)}")
    wide[names] = wide[names].replace([np.inf, -np.inf], np.nan)
    factors = wide.melt(
        id_vars=["date", "ticker"], value_vars=names,
        var_name="factor_name", value_name="factor_value",
    )
    if not factors["factor_value"].notna().any():
        raise ValueError("No usable factor observations; check the lookback period.")
    labels = compute_forward_returns(prices, horizons=periods)
    if not labels["forward_return"].notna().any():
        raise ValueError("No usable forward returns; check the horizon.")
    daily_ic, ic_summary = run_ic_analysis(factors, labels, min_obs=min_obs)
    _, quantile_returns, spread, quantile_summary = run_quantile_analysis(
        factors, labels, n_quantiles=n_quantiles, min_obs=min_obs,
    )
    ic_summary = ic_summary.merge(
        hac_summary(daily_ic, "ic", "ic"), on=["factor_name", "horizon"],
        how="left",
    )
    quantile_summary = quantile_summary.merge(
        hac_summary(spread, "spread", "spread"), on=["factor_name", "horizon"],
        how="left",
    )
    coverage = factors.groupby("factor_name")["factor_value"].agg(
        total_rows="size", valid_rows="count"
    ).reset_index()
    coverage["missing_share"] = 1 - coverage["valid_rows"] / coverage["total_rows"]
    model_result = None
    if test_start is not None:
        model_result = _holdout_model(
            wide, labels, prices, names, model_horizon, test_start,
        )

    output.mkdir(parents=True, exist_ok=False)
    tables = {
        "daily_ic": daily_ic, "ic_summary": ic_summary,
        "quantile_returns": quantile_returns, "quantile_spread": spread,
        "quantile_summary": quantile_summary, "factor_coverage": coverage,
    }
    for name, table in tables.items():
        table.to_csv(output / f"{name}.csv", index=False)
    if model_result is not None:
        predictions, metrics = model_result
        predictions.to_csv(output / "holdout_predictions.csv", index=False)
        (output / "holdout_metrics.json").write_text(
            json.dumps(metrics, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )

    manifest = {
        "status": "completed",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "input_filename": source.name,
        "input_sha256": hashlib.sha256(payload).hexdigest(),
        "rows": len(prices),
        "tickers": int(prices["ticker"].nunique()),
        "first_date": prices["date"].min().isoformat(),
        "last_date": prices["date"].max().isoformat(),
        "factors": names, "horizons": periods,
        "min_obs": min_obs, "n_quantiles": n_quantiles,
        "test_start": test_start, "model_horizon": model_horizon,
        "python": platform.python_version(),
        "dependencies": {
            package: version(package) for package in
            ("numpy", "pandas", "scipy", "scikit-learn", "statsmodels")
        },
        "warnings": [
            "Use one market/session calendar per run; no FX normalization.",
            "Horizons count observed ticker rows, not a verified exchange calendar.",
            "Input provenance and point-in-time universe membership are unverified.",
            "HAC uses horizon minus one observed IC periods; missing dates matter.",
            "Factor diagnostics use the full sample; no multiple-testing correction.",
            "Quantile spreads are not portfolio returns or a cost-adjusted backtest.",
        ],
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return output
