# Reproducible factor studies

## Quick start

Install the package with `python -m pip install -e ".[dev]"`, then prepare a local normalized price CSV (date, ticker, adj_close, volume) from a single market and session calendar. Use a sufficiently long history for your selected factor lookbacks and horizons. The default minimum cross-section is ten assets.

```bash
stock-alpha-lab study --prices data/raw/prices.csv --output runs/study-001
```

Optional fixed, predeclared Ridge holdout:

```bash
stock-alpha-lab study --prices data/raw/prices.csv --output runs/study-002 --test-start 2024-01-01 --model-horizon 20
```

Choose the holdout date and factor set before examining test results. Both examples require your own data; no market returns are bundled or fabricated.

## Outputs

- Daily and summary Spearman IC, sample counts and HAC diagnostics.
- Quantile forward-return tables, top-minus-bottom spread and HAC diagnostics.
- Factor coverage and missing-value shares.
- Optional Ridge predictions and RMSE versus training-mean baseline.
- A manifest with input SHA-256, dates, settings, dependency versions and warnings. Use a fresh output directory for every run.

## Methodology and boundaries

The pipeline reuses existing price-factor and validation modules. Forward horizons count observed sessions per ticker. Same-close forward returns are research labels, not executable trades; exchange-calendar alignment, delisting-aware history and point-in-time universe membership remain the researcher's responsibility. Mixed markets and currency comparisons are not supported by this workflow. No trade instructions are produced.

HAC standard errors use an intercept-only regression with Bartlett weights and horizon-minus-one lags over available daily observations. Missing dates and long-range dependence can undermine this approximation. The existing ordinary t-statistics remain descriptive; neither statistic corrects multiple testing.

The optional Ridge holdout trains scaling and model parameters on training observations only. It removes training rows whose realized label-end date is on or after the test boundary. The baseline predicts the training sample mean. The model uses one fixed alpha and one holdout, not a tuned or multi-fold walk-forward backtest. Full-sample factor diagnostics must not be used to choose features for a supposedly untouched holdout. Existing legacy walk-forward helpers do not yet enforce label-end purging.

## Design references

- [Microsoft Qlib](https://github.com/microsoft/qlib): workflow orchestration and experiment reproducibility.
- [Quantopian Alphalens](https://github.com/quantopian/alphalens): cross-sectional rank IC and quantile diagnostics.
- [QuantConnect LEAN](https://github.com/QuantConnect/Lean): future reference for realistic portfolio simulation.

These are methodological references, not imported code or endorsements. The current pipeline is research-only and does not implement portfolio execution, transaction costs, or live trading.
