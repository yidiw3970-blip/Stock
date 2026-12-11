"""Offline unit fixtures; numbers are synthetic and not market evidence."""

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from stock_alpha_lab.research.workflow import (
    label_end_dates,
    purged_holdout,
    run_factor_study,
    validate_prices,
)


def _fixture() -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=110)
    rows = []
    for i in range(6):
        for j, date in enumerate(dates):
            rows.append({
                "date": date, "ticker": f"TEST{i}",
                "adj_close": 100 + j * (i + 1) / 10 + np.sin(j / 5 + i),
                "volume": 1000 + j,
            })
    return pd.DataFrame(rows)


def test_duplicate_and_invalid_prices_rejected():
    data = _fixture()
    with pytest.raises(ValueError, match="Duplicate"):
        validate_prices(pd.concat([data, data.iloc[:1]]))
    data.loc[0, "adj_close"] = 0
    with pytest.raises(ValueError, match="positive"):
        validate_prices(data)


def test_label_ends_and_purge():
    data = validate_prices(_fixture())
    ends = label_end_dates(data, 5)
    first = ends.loc[ends["ticker"].eq("TEST0")]
    assert first.iloc[0]["label_end_date"] == first.iloc[5]["date"]
    assert first.tail(5)["label_end_date"].isna().all()
    train, test = purged_holdout(ends, "2024-03-01")
    assert train["label_end_date"].max() < pd.Timestamp("2024-03-01")
    assert test["date"].min() >= pd.Timestamp("2024-03-01")
    assert len(train) < int((ends["date"] < pd.Timestamp("2024-03-01")).sum())


def test_study_artifacts_and_holdout(tmp_path):
    path = tmp_path / "fixture.csv"
    _fixture().to_csv(path, index=False)
    out = tmp_path / "run"
    run_factor_study(
        path, out, factor_names=["momentum_20d"], horizons=[5],
        n_quantiles=3, min_obs=6, test_start="2024-04-01", model_horizon=5,
    )
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert manifest["rows"] == 660
    assert manifest["tickers"] == 6
    summary = pd.read_csv(out / "ic_summary.csv")
    assert summary["ic_count"].iloc[0] > 0
    assert "ic_hac_t_stat" in summary.columns
    metrics = json.loads((out / "holdout_metrics.json").read_text())
    assert metrics["last_train_label_end"] < metrics["first_test_date"]
    assert metrics["purged_rows"] > 0
    assert metrics["rmse"] >= 0
    with pytest.raises(FileExistsError):
        run_factor_study(path, out)
