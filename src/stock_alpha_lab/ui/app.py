"""Minimal Streamlit app for Stock Alpha Lab."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from stock_alpha_lab.data_sources.universe import load_supply_chain_map
from stock_alpha_lab.factors.price_factors import compute_price_factors

SUPPLY_CHAIN_MAP_PATH = Path("data/watchlists/supply_chain_map.csv")
PRICES_PATH = Path("data/raw/prices.csv")


def main() -> None:
    """Render the initial project status page."""

    st.set_page_config(page_title="Stock Alpha Lab")
    st.title("Stock Alpha Lab")
    st.subheader(
        "Quant factor research platform inspired by Serenity Lens and JACKAL Lens"
    )
    st.warning("Research only. Not financial advice.")
    st.info("Local research workspace. Run the CLI to generate experiments.")
    render_research_universe()
    render_price_factor_preview()
    render_experiment_results()


def render_research_universe() -> None:
    """Render the local research universe template."""

    st.header("Research Universe")

    try:
        supply_chain_map = load_supply_chain_map(SUPPLY_CHAIN_MAP_PATH)
    except (FileNotFoundError, OSError, ValueError) as exc:
        st.warning(f"Unable to load research universe: {exc}")
        return

    st.dataframe(supply_chain_map, use_container_width=True)


def render_price_factor_preview() -> None:
    """Render a local price factor preview if price data exists."""

    st.header("Price Factor Preview")

    if not PRICES_PATH.exists():
        st.warning("Price data not found at data/raw/prices.csv.")
        return

    try:
        prices = pd.read_csv(PRICES_PATH)
        factors = compute_price_factors(prices)
    except (OSError, ValueError) as exc:
        st.warning(f"Unable to compute price factor preview: {exc}")
        return

    if factors.empty:
        st.warning("Price factor preview is empty.")
        return

    st.dataframe(factors.tail(50), use_container_width=True)


def render_experiment_results() -> None:
    """Display saved local experiment artifacts without downloading new data."""
    st.header("Factor Research Results")
    root = Path("runs")
    manifests = sorted(root.glob("*/manifest.json")) if root.exists() else []
    if not manifests:
        st.info("No completed experiments found. Run stock-alpha-lab study first.")
        return
    names = [path.parent.name for path in manifests]
    selected = st.selectbox("Experiment", names)
    folder = root / selected
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        summary = pd.read_csv(folder / "ic_summary.csv")
        daily = pd.read_csv(folder / "daily_ic.csv", parse_dates=["date"])
        quantiles = pd.read_csv(folder / "quantile_returns.csv")
        coverage = pd.read_csv(folder / "factor_coverage.csv")
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Cannot read experiment: {exc}")
        return
    st.caption(f"Input SHA-256: {manifest.get('input_sha256', 'Unavailable')}")
    cols = st.columns(3)
    cols[0].metric("Price observations", manifest.get("rows", 0))
    cols[1].metric("Assets", manifest.get("tickers", 0))
    cols[2].metric("Factors", len(manifest.get("factors", [])))
    st.subheader("Rank IC")
    st.dataframe(summary, use_container_width=True)
    if not daily.empty:
        factor = st.selectbox("Factor", sorted(daily["factor_name"].unique()))
        subset = daily.loc[daily["factor_name"].eq(factor)]
        horizon = st.selectbox("Forward horizon", sorted(subset["horizon"].unique()))
        ic = subset.loc[subset["horizon"].eq(horizon)].set_index("date")["ic"]
        st.line_chart(ic.sort_index())
        q = quantiles.loc[
            quantiles["factor_name"].eq(factor) & quantiles["horizon"].eq(horizon)
        ]
        if not q.empty:
            st.subheader("Mean forward return by quantile")
            st.bar_chart(q.groupby("quantile")["mean_return"].mean())
    st.subheader("Factor coverage")
    st.dataframe(coverage, use_container_width=True)
    metrics_path = folder / "holdout_metrics.json"
    if metrics_path.exists():
        try:
            metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            st.subheader("Purged holdout evaluation")
            left, right = st.columns(2)
            left.metric("Ridge RMSE", f"{metrics['rmse']:.4f}")
            right.metric("Baseline RMSE", f"{metrics['baseline_rmse']:.4f}")
            st.json(metrics, expanded=False)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            st.warning(f"Cannot read holdout metrics: {exc}")
    with st.expander("Methodological warnings and experiment metadata"):
        for warning in manifest.get("warnings", []):
            st.warning(warning)
        st.json(manifest)


if __name__ == "__main__":
    main()
