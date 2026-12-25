"""Command-line interface for the offline portfolio tracker."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .calculator import analyze_portfolio
from .models import PortfolioSummary, PortfolioValidationError
from .reporter import write_summary_csv, write_summary_markdown
from .validator import load_and_validate_holdings


def run_pipeline(
    input_path: str | Path,
    md_output: str | Path = "summary.md",
    csv_output: str | Path = "summary.csv",
) -> PortfolioSummary:
    """Validate CSV, calculate metrics, and write outputs only when everything succeeds."""
    holdings = load_and_validate_holdings(input_path)
    summary = analyze_portfolio(holdings)
    write_summary_markdown(summary, md_output)
    write_summary_csv(summary, csv_output)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="portfolio_tracker",
        description="本機離線個人投資組合試算與報表工具（純標準函式庫、不連網、不自動抓價）",
    )
    parser.add_argument(
        "-i",
        "--input",
        default="holdings.csv",
        help="輸入持股 CSV 路徑（預設：holdings.csv；測試可用 holdings.example.csv）",
    )
    parser.add_argument(
        "--md-out",
        default="summary.md",
        help="輸出 Markdown 報表路徑（預設：summary.md）",
    )
    parser.add_argument(
        "--csv-out",
        default="summary.csv",
        help="輸出 CSV 報表路徑（預設：summary.csv）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        run_pipeline(
            input_path=args.input,
            md_output=args.md_out,
            csv_output=args.csv_out,
        )
    except PortfolioValidationError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(f"報表已產生：{args.md_out}、{args.csv_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
