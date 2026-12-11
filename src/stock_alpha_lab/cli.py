"""Command-line interface for local quantitative research."""

from __future__ import annotations

import argparse

from stock_alpha_lab.research.workflow import DEFAULT_FACTORS, run_factor_study


def main(argv: list[str] | None = None) -> int:
    """Dispatch a reproducible research study."""
    parser = argparse.ArgumentParser(
        prog="stock-alpha-lab", description="Research only. No automated trading."
    )
    commands = parser.add_subparsers(dest="command")
    study = commands.add_parser("study", help="Evaluate factors on a local price CSV")
    study.add_argument("--prices", required=True)
    study.add_argument("--output", required=True)
    study.add_argument("--factors", nargs="+", default=list(DEFAULT_FACTORS))
    study.add_argument("--horizons", nargs="+", type=int, default=[5, 20, 60])
    study.add_argument("--quantiles", type=int, default=5)
    study.add_argument("--min-obs", type=int, default=10)
    study.add_argument("--test-start", help="Optional preselected holdout start date")
    study.add_argument("--model-horizon", type=int, default=20)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    try:
        path = run_factor_study(
            args.prices, args.output, factor_names=args.factors,
            horizons=args.horizons, n_quantiles=args.quantiles,
            min_obs=args.min_obs, test_start=args.test_start,
            model_horizon=args.model_horizon,
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Research outputs saved to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
