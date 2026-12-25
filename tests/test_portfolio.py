"""Comprehensive unit tests for portfolio_tracker using Python stdlib unittest."""

from __future__ import annotations

import csv
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from portfolio_tracker.calculator import analyze_portfolio
from portfolio_tracker.models import (
    CategoryBreakdown,
    ConcentrationWarning,
    DividendEvent,
    Holding,
    HoldingMetrics,
    PortfolioSummary,
    PortfolioValidationError,
)
from portfolio_tracker.reporter import (
    CONCENTRATION_DISCLAIMER_ZH,
    SUMMARY_CSV_COLUMNS,
    format_amount,
    format_percent,
    render_summary_markdown,
    write_summary_csv,
    write_summary_markdown,
)
from portfolio_tracker.validator import load_and_validate_holdings, parse_holdings_csv

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CSV = REPO_ROOT / "holdings.example.csv"

CSV_HEADER = (
    "type,symbol,name,quantity,avg_cost,current_price,"
    "dividend_per_share,ex_dividend_date,note"
)

FORBIDDEN_ADVICE_PHRASES: tuple[str, ...] = (
    "建議賣出",
    "建議買進",
    "建議減碼",
    "建議加碼",
    "建議買",
    "建議賣",
    "減碼",
    "加碼",
    "應調整",
    "賣出部分",
    "買進更多",
    "逢低承接",
    "獲利了結",
)


class TestFormattingHelpers(unittest.TestCase):
    """Unit tests for amount and percentage formatting helpers."""

    def test_format_amount_rounding_and_separators(self) -> None:
        self.assertEqual(format_amount(Decimal("1000000")), "1,000,000")
        self.assertEqual(format_amount(Decimal("1234.5")), "1,234.50")
        self.assertEqual(format_amount(Decimal("1234.504")), "1,234.50")
        self.assertEqual(format_amount(Decimal("1234.505")), "1,234.51")
        self.assertEqual(format_amount(Decimal("-1234.505")), "-1,234.51")
        self.assertEqual(format_amount(Decimal("999.995")), "1,000")
        self.assertEqual(format_amount(Decimal("60000"), signed=True), "+60,000")
        self.assertEqual(format_amount(Decimal("-60000"), signed=True), "-60,000")
        self.assertEqual(format_amount(Decimal("0"), signed=True), "0")
        self.assertEqual(format_amount(Decimal("-0.001"), signed=True), "0")

    def test_format_percent_rounding_and_sign(self) -> None:
        self.assertEqual(format_percent(Decimal("45")), "45.0%")
        self.assertEqual(format_percent(Decimal("-6.25")), "-6.3%")
        self.assertEqual(format_percent(Decimal("12.45"), signed=True), "+12.5%")
        self.assertEqual(format_percent(Decimal("12.5"), signed=True), "+12.5%")
        self.assertEqual(format_percent(Decimal("0"), signed=True), "0.0%")
        self.assertEqual(format_percent(Decimal("-0.01"), signed=True), "0.0%")


class TestExamplePortfolioEndToEnd(unittest.TestCase):
    """End-to-end verification and manual reconciliation of holdings.example.csv."""

    def test_example_csv_reconciliation_and_outputs(self) -> None:
        holdings = load_and_validate_holdings(EXAMPLE_CSV)
        self.assertEqual(len(holdings), 5)

        summary = analyze_portfolio(holdings)

        # Core portfolio totals reconciled by hand
        self.assertEqual(summary.total_assets, Decimal("1000000"))
        self.assertEqual(summary.total_liabilities, Decimal("250000"))
        self.assertEqual(summary.net_worth, Decimal("750000"))
        self.assertEqual(summary.total_cost, Decimal("940000"))
        self.assertEqual(summary.investment_market_value, Decimal("800000"))
        self.assertEqual(summary.investment_cost, Decimal("740000"))
        self.assertEqual(summary.total_unrealized_pnl, Decimal("60000"))
        self.assertEqual(
            format_percent(summary.total_return_rate_pct, signed=True), "+6.4%"
        )
        self.assertEqual(
            format_percent(summary.investment_return_rate_pct, signed=True), "+8.1%"
        )

        # Weight ranking: 0050 (45.0%) > 0056 (20.0%) / CASH-TWD (20.0%) > FND-GLOBAL (15.0%) > LOAN-HOME (-25.0%)
        ordered_symbols = [item.holding.symbol for item in summary.holdings]
        self.assertEqual(
            ordered_symbols,
            ["0050", "0056", "CASH-TWD", "FND-GLOBAL", "LOAN-HOME"],
        )
        weights_by_symbol = {
            item.holding.symbol: format_percent(item.weight_pct)
            for item in summary.holdings
        }
        self.assertEqual(
            weights_by_symbol,
            {
                "0050": "45.0%",
                "0056": "20.0%",
                "CASH-TWD": "20.0%",
                "FND-GLOBAL": "15.0%",
                "LOAN-HOME": "-25.0%",
            },
        )

        # Category breakdown order and totals
        self.assertEqual(
            [cat.asset_type for cat in summary.categories],
            ["etf", "fund", "cash", "loan"],
        )
        cats = {cat.asset_type: cat for cat in summary.categories}
        self.assertEqual(cats["etf"].market_value, Decimal("650000"))
        self.assertEqual(format_percent(cats["etf"].weight_pct), "65.0%")
        self.assertFalse(cats["etf"].is_concentrated)
        self.assertEqual(cats["loan"].net_value_impact, Decimal("-250000"))
        self.assertEqual(format_percent(cats["loan"].weight_pct), "-25.0%")

        # Dividend calendar: 2026-04-20 (5,500) then 2026-07-18 (6,000), total 11,500
        self.assertEqual(len(summary.dividend_calendar), 2)
        self.assertEqual(
            summary.dividend_calendar[0].ex_dividend_date, date(2026, 4, 20)
        )
        self.assertEqual(summary.dividend_calendar[0].symbol, "0056")
        self.assertEqual(
            summary.dividend_calendar[0].estimated_dividend, Decimal("5500")
        )
        self.assertEqual(
            summary.dividend_calendar[1].ex_dividend_date, date(2026, 7, 18)
        )
        self.assertEqual(summary.dividend_calendar[1].symbol, "0050")
        self.assertEqual(
            summary.dividend_calendar[1].estimated_dividend, Decimal("6000")
        )
        self.assertEqual(summary.total_estimated_dividend, Decimal("11500"))

        # Single holding concentration triggered for 0050 (45.0% > 40.0%) only
        self.assertEqual(len(summary.concentration_warnings), 1)
        warning = summary.concentration_warnings[0]
        self.assertEqual(warning.scope, "single_holding")
        self.assertEqual(warning.target_key, "0050")

        # Markdown and CSV outputs
        with tempfile.TemporaryDirectory() as tmpdir:
            md_path = write_summary_markdown(
                summary, Path(tmpdir) / "nested" / "summary.md"
            )
            csv_path = write_summary_csv(
                summary, Path(tmpdir) / "nested" / "summary.csv"
            )
            self.assertTrue(md_path.is_file())
            self.assertTrue(csv_path.is_file())

            md_text = md_path.read_text(encoding="utf-8")
            for expected in (
                "# 個人投資組合總覽報表",
                "1,000,000",
                "250,000",
                "750,000",
                "940,000",
                "+60,000",
                "+6.4%",
                "+8.1%",
                "45.0%",
                "-25.0%",
                "2026-04-20",
                "5,500",
                "2026-07-18",
                "6,000",
                "11,500",
                "月還款 15,000 元",
                CONCENTRATION_DISCLAIMER_ZH,
            ):
                self.assertIn(expected, md_text)

            for phrase in FORBIDDEN_ADVICE_PHRASES:
                self.assertNotIn(phrase, md_text)

            with csv_path.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(tuple(rows[0]), SUMMARY_CSV_COLUMNS)
            self.assertEqual(len(rows), 6)  # header + 5 holdings
            row_map = {
                row[1]: dict(zip(SUMMARY_CSV_COLUMNS, row)) for row in rows[1:]
            }
            self.assertEqual(row_map["0050"]["weight_pct"], "45.0")
            self.assertEqual(row_map["0050"]["estimated_dividend"], "6000")
            self.assertIn("40.0%", row_map["0050"]["concentration_flag"])
            self.assertEqual(row_map["FND-GLOBAL"]["return_rate_pct"], "-6.3")
            self.assertEqual(row_map["LOAN-HOME"]["net_value_impact"], "-250000")
            self.assertEqual(row_map["LOAN-HOME"]["weight_pct"], "-25.0")
            self.assertEqual(row_map["LOAN-HOME"]["note"], "月還款 15,000 元")


class TestLiabilitiesAndNegativeNetWorth(unittest.TestCase):
    """Tests for multiple loans, negative net worth, and loan notes."""

    def test_multiple_loans_negative_net_worth_and_note_preservation(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "etf,0050,台灣50,1000,100,110,2,2026-07-01,核心部位",
                "cash,CASH-TWD,活存,190000,1,1,0,,備用金",
                'loan,LOAN-CAR,汽車貸款,150000,1,1,0,,"月還款 8,500 元"',
                'loan,LOAN-HOME,房屋貸款,400000,1,1,0,,"月還款 18,000 元"',
            ]
        )
        holdings = parse_holdings_csv(csv_text)
        summary = analyze_portfolio(holdings)

        self.assertEqual(summary.total_assets, Decimal("300000"))
        self.assertEqual(summary.total_liabilities, Decimal("550000"))
        self.assertEqual(summary.net_worth, Decimal("-250000"))

        # Assets precede loans; loans sorted by market_value descending
        symbols = [item.holding.symbol for item in summary.holdings]
        self.assertEqual(symbols, ["CASH-TWD", "0050", "LOAN-HOME", "LOAN-CAR"])

        loan_items = [
            item for item in summary.holdings if item.holding.asset_type == "loan"
        ]
        self.assertEqual(loan_items[0].net_value_impact, Decimal("-400000"))
        self.assertEqual(loan_items[1].net_value_impact, Decimal("-150000"))
        for loan in loan_items:
            self.assertEqual(loan.unrealized_pnl, Decimal("0"))
            self.assertEqual(loan.return_rate_pct, Decimal("0"))
            self.assertEqual(loan.estimated_dividend, Decimal("0"))
            self.assertFalse(loan.is_concentrated)

        # Loans must never trigger concentration warnings
        warning_targets = {w.target_key for w in summary.concentration_warnings}
        self.assertNotIn("LOAN-HOME", warning_targets)
        self.assertNotIn("LOAN-CAR", warning_targets)
        self.assertNotIn("loan", warning_targets)

        md = render_summary_markdown(summary)
        self.assertIn("-250,000", md)
        self.assertIn("月還款 18,000 元", md)
        self.assertIn("月還款 8,500 元", md)


class TestDividendCalendar(unittest.TestCase):
    """Tests for dividend estimation, date ordering, undated entries, and zero filtering."""

    def test_dividend_sorting_undated_last_and_zero_excluded(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "etf,00878,國泰永續高股息,2000,20,22,0.5,2026-08-18,",
                "etf,0056,元大高股息,1000,35,38,1.2,2026-04-15,",
                "etf,0050,元大台灣50,1000,150,160,2.5,,尚未公告除息日",
                "fund,FND-BOND,債券配息基金,1000,10,10,0.4,2026-04-15,",
                "fund,FND-ACC,累積型基金,1000,15,16,0,2026-03-01,零配息不列入",
                "cash,CASH-TWD,活存,100000,1,1,0,,",
            ]
        )
        holdings = parse_holdings_csv(csv_text)
        summary = analyze_portfolio(holdings)

        # 4 dividend-paying holdings; FND-ACC and CASH-TWD excluded
        self.assertEqual(
            [(e.ex_dividend_date, e.symbol) for e in summary.dividend_calendar],
            [
                (date(2026, 4, 15), "0056"),
                (date(2026, 4, 15), "FND-BOND"),
                (date(2026, 8, 18), "00878"),
                (None, "0050"),
            ],
        )
        # 1200 + 400 + 1000 + 2500 = 5100
        self.assertEqual(summary.total_estimated_dividend, Decimal("5100"))

        md = render_summary_markdown(summary)
        self.assertIn("| 未定 | 0050 |", md)
        self.assertIn("5,100", md)

    def test_no_dividends_renders_clear_message(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "fund,FND-ACC,累積型基金,1000,10,11,0,,",
                "cash,CASH-TWD,活存,10000,1,1,0,,",
            ]
        )
        summary = analyze_portfolio(parse_holdings_csv(csv_text))
        self.assertEqual(summary.dividend_calendar, [])
        self.assertEqual(summary.total_estimated_dividend, Decimal("0"))
        md = render_summary_markdown(summary)
        self.assertIn("目前無預估配息之標的", md)


class TestConcentrationThresholds(unittest.TestCase):
    """Boundary tests for single-holding (>40%) and category (>80%) alerts."""

    def test_exact_40_percent_single_holding_does_not_trigger(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "etf,0050,台灣50,400,100,100,0,,",
                "fund,FND-1,基金一,300,100,100,0,,",
                "cash,CASH-TWD,活存,30000,1,1,0,,",
            ]
        )
        summary = analyze_portfolio(parse_holdings_csv(csv_text))
        self.assertEqual(summary.concentration_warnings, [])
        self.assertTrue(all(not h.is_concentrated for h in summary.holdings))
        md = render_summary_markdown(summary)
        self.assertIn(
            "目前無標的或類型超過集中度門檻（單一標的 > 40.0%、同類型 > 80.0%）。",
            md,
        )
        self.assertIn(CONCENTRATION_DISCLAIMER_ZH, md)

    def test_above_40_percent_single_holding_triggers(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "etf,0050,台灣50,401,100,100,0,,",
                "fund,FND-1,基金一,300,100,100,0,,",
                "cash,CASH-TWD,活存,29900,1,1,0,,",
            ]
        )
        summary = analyze_portfolio(parse_holdings_csv(csv_text))
        self.assertEqual(len(summary.concentration_warnings), 1)
        self.assertEqual(summary.concentration_warnings[0].scope, "single_holding")
        self.assertEqual(summary.concentration_warnings[0].target_key, "0050")
        holding_map = {h.holding.symbol: h for h in summary.holdings}
        self.assertTrue(holding_map["0050"].is_concentrated)
        self.assertFalse(holding_map["FND-1"].is_concentrated)

    def test_exact_80_percent_category_does_not_trigger(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "etf,ETF-A,標的A,300,100,100,0,,",
                "etf,ETF-B,標的B,300,100,100,0,,",
                "etf,ETF-C,標的C,200,100,100,0,,",
                "cash,CASH-TWD,活存,20000,1,1,0,,",
            ]
        )
        summary = analyze_portfolio(parse_holdings_csv(csv_text))
        self.assertEqual(summary.concentration_warnings, [])
        cats = {c.asset_type: c for c in summary.categories}
        self.assertFalse(cats["etf"].is_concentrated)

    def test_above_80_percent_category_triggers_without_advice_words(self) -> None:
        csv_text = "\n".join(
            [
                CSV_HEADER,
                "etf,ETF-A,標的A,450,100,100,0,,",
                "etf,ETF-B,標的B,360,100,100,0,,",
                "cash,CASH-TWD,活存,19000,1,1,0,,",
            ]
        )
        summary = analyze_portfolio(parse_holdings_csv(csv_text))
        scopes = {(w.scope, w.target_key) for w in summary.concentration_warnings}
        self.assertEqual(scopes, {("single_holding", "ETF-A"), ("category", "etf")})

        cats = {c.asset_type: c for c in summary.categories}
        self.assertTrue(cats["etf"].is_concentrated)

        md = render_summary_markdown(summary)
        self.assertIn(CONCENTRATION_DISCLAIMER_ZH, md)
        for warning in summary.concentration_warnings:
            for phrase in FORBIDDEN_ADVICE_PHRASES:
                self.assertNotIn(phrase, warning.message_zh)
        for phrase in FORBIDDEN_ADVICE_PHRASES:
            self.assertNotIn(phrase, md)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = write_summary_csv(summary, Path(tmpdir) / "summary.csv")
            csv_content = csv_path.read_text(encoding="utf-8")
            for phrase in FORBIDDEN_ADVICE_PHRASES:
                self.assertNotIn(phrase, csv_content)
            self.assertIn("單一標的>40.0%;同類型>80.0%", csv_content)


class TestValidationErrors(unittest.TestCase):
    """Tests for CSV structural and field validation errors."""

    def test_missing_header_column_reports_column_name(self) -> None:
        bad_csv = "\n".join(
            [
                "type,symbol,name,quantity,avg_cost,current_price,dividend_per_share,note",
                "etf,0050,台灣50,100,100,110,1,",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        self.assertTrue(
            any(
                issue.row_number == 1 and issue.column == "ex_dividend_date"
                for issue in ctx.exception.issues
            )
        )
        self.assertIn("ex_dividend_date", str(ctx.exception))

    def test_insufficient_columns_in_row(self) -> None:
        bad_csv = "\n".join(
            [
                CSV_HEADER,
                "etf,0050,台灣50,100,100,110,1,2026-07-01,ok",
                "etf,0056,高股息,100,30",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        self.assertTrue(
            any(issue.row_number == 3 for issue in ctx.exception.issues)
        )
        self.assertIn("第 3 列", str(ctx.exception))

    def test_blank_required_fields(self) -> None:
        bad_csv = "\n".join(
            [
                CSV_HEADER,
                "etf,,台灣50,100,100,110,0,,",
                "etf,0056,,100,30,32,0,,",
                ",0050,台灣50,100,100,110,0,,",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        found = {(i.row_number, i.column) for i in ctx.exception.issues}
        self.assertIn((2, "symbol"), found)
        self.assertIn((3, "name"), found)
        self.assertIn((4, "type"), found)

    def test_invalid_type(self) -> None:
        bad_csv = "\n".join(
            [
                CSV_HEADER,
                "crypto,BTC,比特幣,1,100000,120000,0,,",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        found = {(i.row_number, i.column) for i in ctx.exception.issues}
        self.assertIn((2, "type"), found)

    def test_invalid_number_format_and_negative_values(self) -> None:
        bad_csv = "\n".join(
            [
                CSV_HEADER,
                "etf,0050,台灣50,abc,100,110,0,,",
                "etf,0056,高股息,100,-10,35,-1,,",
                "loan,LOAN-1,房貸,-250000,1,1,0,,",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        found = {(i.row_number, i.column) for i in ctx.exception.issues}
        self.assertIn((2, "quantity"), found)
        self.assertIn((3, "avg_cost"), found)
        self.assertIn((3, "dividend_per_share"), found)
        self.assertIn((4, "quantity"), found)
        loan_issues = [
            i for i in ctx.exception.issues if i.row_number == 4 and i.column == "quantity"
        ]
        self.assertTrue(any("正數" in i.message for i in loan_issues))

    def test_cash_and_loan_price_must_be_one(self) -> None:
        bad_csv = "\n".join(
            [
                CSV_HEADER,
                "cash,CASH-TWD,活存,10000,1.5,1,0,,",
                "loan,LOAN-HOME,房貸,200000,1,2,0,,",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        found = {(i.row_number, i.column) for i in ctx.exception.issues}
        self.assertIn((2, "avg_cost"), found)
        self.assertIn((3, "current_price"), found)

    def test_invalid_date_formats(self) -> None:
        bad_csv = "\n".join(
            [
                CSV_HEADER,
                "etf,0050,台灣50,100,100,110,1,2026/07/01,",
                "etf,0056,高股息,100,30,35,1,2026-02-30,",
            ]
        )
        with self.assertRaises(PortfolioValidationError) as ctx:
            parse_holdings_csv(bad_csv)
        found = {(i.row_number, i.column) for i in ctx.exception.issues}
        self.assertIn((2, "ex_dividend_date"), found)
        self.assertIn((3, "ex_dividend_date"), found)

    def test_validation_failure_produces_no_output_files(self) -> None:
        import contextlib
        import io

        from portfolio_tracker.cli import main as cli_main

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            bad_input = tmp / "bad.csv"
            bad_input.write_text(
                f"{CSV_HEADER}\netf,0050,台灣50,not_a_number,100,110,0,,\n",
                encoding="utf-8",
            )
            md_out = tmp / "out" / "summary.md"
            csv_out = tmp / "out" / "summary.csv"

            stderr_buf = io.StringIO()
            with contextlib.redirect_stderr(stderr_buf):
                exit_code = cli_main(
                    [
                        "--input",
                        str(bad_input),
                        "--md-out",
                        str(md_out),
                        "--csv-out",
                        str(csv_out),
                    ]
                )
            self.assertEqual(exit_code, 1)
            self.assertIn("第 2 列", stderr_buf.getvalue())
            self.assertIn("quantity", stderr_buf.getvalue())
            self.assertFalse(md_out.exists())
            self.assertFalse(csv_out.exists())
            self.assertFalse((tmp / "out").exists())

    def test_cli_succeeds_on_example_csv(self) -> None:
        import contextlib
        import io

        from portfolio_tracker.cli import main as cli_main

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            md_out = tmp / "summary.md"
            csv_out = tmp / "summary.csv"
            stdout_buf = io.StringIO()
            with contextlib.redirect_stdout(stdout_buf):
                exit_code = cli_main(
                    [
                        "--input",
                        str(EXAMPLE_CSV),
                        "--md-out",
                        str(md_out),
                        "--csv-out",
                        str(csv_out),
                    ]
                )
            self.assertEqual(exit_code, 0)
            self.assertTrue(md_out.is_file())
            self.assertTrue(csv_out.is_file())

    def test_utf8_bom_csv_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bom_csv = Path(tmpdir) / "bom.csv"
            bom_csv.write_text(
                f"{CSV_HEADER}\ncash,CASH-TWD,活存,50000,1,1,0,,BOM測試\n",
                encoding="utf-8-sig",
            )
            holdings = load_and_validate_holdings(bom_csv)
            self.assertEqual(len(holdings), 1)
            self.assertEqual(holdings[0].asset_type, "cash")
            self.assertEqual(holdings[0].quantity, Decimal("50000"))


class TestReporterStandalone(unittest.TestCase):
    """Standalone reporter tests using a constructed PortfolioSummary."""

    def test_markdown_sections_and_csv_schema(self) -> None:
        h_etf = Holding(
            row_number=2,
            asset_type="etf",
            symbol="0050",
            name="元大台灣50 | 核心",
            quantity=Decimal("1000"),
            avg_cost=Decimal("150.5"),
            current_price=Decimal("160.25"),
            dividend_per_share=Decimal("2.4"),
            ex_dividend_date=date(2026, 7, 18),
            note="核心 | 部位",
        )
        summary = PortfolioSummary(
            total_assets=Decimal("160250"),
            total_liabilities=Decimal("0"),
            net_worth=Decimal("160250"),
            total_cost=Decimal("150500"),
            investment_market_value=Decimal("160250"),
            investment_cost=Decimal("150500"),
            total_unrealized_pnl=Decimal("9750"),
            total_return_rate_pct=Decimal("6.478405"),
            investment_return_rate_pct=Decimal("6.478405"),
            total_estimated_dividend=Decimal("2400"),
            holdings=[
                HoldingMetrics(
                    holding=h_etf,
                    cost_basis=Decimal("150500"),
                    market_value=Decimal("160250"),
                    net_value_impact=Decimal("160250"),
                    unrealized_pnl=Decimal("9750"),
                    return_rate_pct=Decimal("6.478405"),
                    weight_pct=Decimal("100"),
                    estimated_dividend=Decimal("2400"),
                    is_concentrated=True,
                )
            ],
            categories=[
                CategoryBreakdown(
                    asset_type="etf",
                    label_zh="ETF",
                    count=1,
                    cost_basis=Decimal("150500"),
                    market_value=Decimal("160250"),
                    net_value_impact=Decimal("160250"),
                    unrealized_pnl=Decimal("9750"),
                    weight_pct=Decimal("100"),
                    is_concentrated=True,
                )
            ],
            dividend_calendar=[
                DividendEvent(
                    ex_dividend_date=date(2026, 7, 18),
                    symbol="0050",
                    name="元大台灣50 | 核心",
                    asset_type="etf",
                    quantity=Decimal("1000"),
                    dividend_per_share=Decimal("2.4"),
                    estimated_dividend=Decimal("2400"),
                )
            ],
            concentration_warnings=[
                ConcentrationWarning(
                    scope="single_holding",
                    target_key="0050",
                    target_label="0050（元大台灣50）",
                    actual_pct=Decimal("100"),
                    threshold_pct=Decimal("40"),
                    message_zh="單一標的 0050 占總資產 100.0%，已超過 40.0% 門檻（僅為集中度標示）。",
                )
            ],
        )

        md = render_summary_markdown(summary)
        for heading in (
            "# 個人投資組合總覽報表",
            "## 一、總覽摘要",
            "## 二、集中度警示",
            "## 三、資產與負債分類占比",
            "## 四、各標的明細與占比排序",
            "## 五、配息日曆估算",
        ):
            self.assertIn(heading, md)
        self.assertIn("160,250", md)
        self.assertIn("150.50", md)
        self.assertIn("160.25", md)
        self.assertIn("+6.5%", md)
        self.assertIn("元大台灣50 \\| 核心", md)
        self.assertIn("核心 \\| 部位", md)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = write_summary_csv(summary, Path(tmpdir) / "summary.csv")
            with csv_path.open("r", encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(tuple(rows[0]), SUMMARY_CSV_COLUMNS)
            self.assertEqual(len(rows), 2)
            record = dict(zip(SUMMARY_CSV_COLUMNS, rows[1]))
            self.assertEqual(record["quantity"], "1000")
            self.assertEqual(record["avg_cost"], "150.5")
            self.assertEqual(record["current_price"], "160.25")
            self.assertEqual(record["return_rate_pct"], "6.5")
            self.assertEqual(record["weight_pct"], "100.0")
            self.assertEqual(record["estimated_dividend"], "2400")
            self.assertEqual(record["ex_dividend_date"], "2026-07-18")
            self.assertEqual(
                record["concentration_flag"], "單一標的>40.0%;同類型>80.0%"
            )


if __name__ == "__main__":
    unittest.main()
