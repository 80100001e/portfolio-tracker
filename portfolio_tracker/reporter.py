"""Markdown and CSV report rendering for portfolio_tracker."""

from __future__ import annotations

import csv
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from .models import (
    CATEGORY_LABELS_ZH,
    CATEGORY_THRESHOLD_PCT,
    PortfolioSummary,
    SINGLE_HOLDING_THRESHOLD_PCT,
)

SUMMARY_CSV_COLUMNS: tuple[str, ...] = (
    "type",
    "symbol",
    "name",
    "quantity",
    "avg_cost",
    "current_price",
    "cost_basis",
    "market_value",
    "net_value_impact",
    "unrealized_pnl",
    "return_rate_pct",
    "weight_pct",
    "dividend_per_share",
    "estimated_dividend",
    "ex_dividend_date",
    "concentration_flag",
    "note",
)

CONCENTRATION_DISCLAIMER_ZH = (
    "本警示僅依門檻客觀標示部位集中度，不構成任何買賣或投資建議。"
)


def format_amount(value: Decimal, signed: bool = False) -> str:
    """Format a monetary amount with thousand separators using ROUND_HALF_UP.

    Rounds to 2 decimal places. Whole numbers (.00) are rendered without
    decimals (e.g. ``1,000,000``); non-integers retain 2 decimals (e.g.
    ``1,234.50``). When ``signed=True``, positive values include a leading
    ``+``, negative values include ``-``, and zero renders as ``0``.
    """
    quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized == 0:
        return "0"

    sign = ""
    if quantized < 0:
        sign = "-"
        quantized = -quantized
    elif signed:
        sign = "+"

    if quantized == quantized.to_integral_value():
        formatted = f"{int(quantized):,}"
    else:
        formatted = f"{quantized:,.2f}"
    return f"{sign}{formatted}"


def format_percent(value: Decimal, signed: bool = False) -> str:
    """Format a percentage with 1 decimal place using ROUND_HALF_UP.

    Zero always renders as ``0.0%``. When ``signed=True``, positive values
    include a leading ``+`` (e.g. ``+12.5%``).
    """
    quantized = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized == 0:
        return "0.0%"

    sign = ""
    if quantized < 0:
        sign = "-"
        quantized = -quantized
    elif signed:
        sign = "+"

    return f"{sign}{quantized:.1f}%"


def _format_quantity(value: Decimal) -> str:
    """Format share/unit quantity with thousand separators and exact decimals."""
    if value == 0:
        return "0"

    normalized = value.normalize()
    sign = "-" if normalized < 0 else ""
    abs_val = abs(normalized)
    if abs_val == abs_val.to_integral_value():
        return f"{sign}{int(abs_val):,}"

    text = format(abs_val, "f")
    int_part, frac_part = text.split(".", 1)
    frac_part = frac_part.rstrip("0")
    return f"{sign}{int(int_part):,}.{frac_part}"


def _format_decimal_plain(value: Decimal) -> str:
    """Format a Decimal as a plain exact numeric string without scientific notation."""
    if value == 0:
        return "0"

    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _format_percent_csv(value: Decimal) -> str:
    """Format a percentage as a 1-decimal numeric string for CSV output."""
    quantized = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized == 0:
        return "0.0"
    return f"{quantized:.1f}"


def _escape_md_cell(text: str) -> str:
    """Escape pipe characters and newlines for Markdown table cells."""
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ")


def render_summary_markdown(summary: PortfolioSummary) -> str:
    """Render a complete Traditional Chinese Markdown portfolio report."""
    lines: list[str] = []

    # 1. 標題與總覽摘要表
    lines.append("# 個人投資組合總覽報表")
    lines.append("")
    lines.append("## 一、總覽摘要")
    lines.append("")
    lines.append("| 項目 | 金額／比率 | 說明 |")
    lines.append("| :--- | ---: | :--- |")

    liability_note = (
        f"以負值 {format_amount(-summary.total_liabilities)} 計入淨值"
        if summary.total_liabilities > 0
        else "目前無負債（以負值計入淨值）"
    )
    lines.append(
        f"| 總資產市值 | {format_amount(summary.total_assets)} | ETF、基金與現金市值總和 |"
    )
    lines.append(
        f"| 總負債 | {format_amount(summary.total_liabilities)} | {liability_note} |"
    )
    lines.append(
        f"| 總淨值 | {format_amount(summary.net_worth)} | 總資產市值 − 總負債 |"
    )
    lines.append(
        f"| 總成本（含現金） | {format_amount(summary.total_cost)} | ETF、基金與現金投入成本總和 |"
    )
    lines.append(
        f"| 投資部位市值（ETF + 基金） | {format_amount(summary.investment_market_value)} | 不含現金之投資部位現值 |"
    )
    lines.append(
        f"| 投資部位成本（ETF + 基金） | {format_amount(summary.investment_cost)} | 不含現金之投資部位投入成本 |"
    )
    lines.append(
        f"| 未實現損益 | {format_amount(summary.total_unrealized_pnl, signed=True)} | 總資產市值 − 總成本（含現金） |"
    )
    lines.append(
        f"| 整體報酬率（含現金） | {format_percent(summary.total_return_rate_pct, signed=True)} | 未實現損益 ÷ 總成本（含現金） |"
    )
    lines.append(
        f"| 投資部位報酬率（ETF + 基金） | {format_percent(summary.investment_return_rate_pct, signed=True)} | 未實現損益 ÷ 投資部位成本 |"
    )
    lines.append(
        f"| 預估年度／期內配息總額 | {format_amount(summary.total_estimated_dividend)} | 配息標的之預估配息總和 |"
    )
    lines.append("")

    # 2. 集中度警示區
    lines.append("## 二、集中度警示")
    lines.append("")
    if summary.concentration_warnings:
        for warning in summary.concentration_warnings:
            lines.append(f"- 【集中度警示】{warning.message_zh}")
    else:
        lines.append(
            f"目前無標的或類型超過集中度門檻（單一標的 > {format_percent(SINGLE_HOLDING_THRESHOLD_PCT)}、"
            f"同類型 > {format_percent(CATEGORY_THRESHOLD_PCT)}）。"
        )
    lines.append("")
    lines.append(f"> 說明：{CONCENTRATION_DISCLAIMER_ZH}")
    lines.append("")

    # 3. 資產與負債分類占比表
    lines.append("## 三、資產與負債分類占比")
    lines.append("")
    lines.append(
        "| 類別 | 筆數 | 成本 | 市值／負債金額 | 淨值影響 | 未實現損益 | 占總資產比 | 集中度標示 |"
    )
    lines.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")
    for category in summary.categories:
        cat_flag = (
            f"超過 {format_percent(CATEGORY_THRESHOLD_PCT)}"
            if category.is_concentrated
            else "—"
        )
        lines.append(
            f"| {_escape_md_cell(category.label_zh)} "
            f"| {category.count} "
            f"| {format_amount(category.cost_basis)} "
            f"| {format_amount(category.market_value)} "
            f"| {format_amount(category.net_value_impact, signed=True)} "
            f"| {format_amount(category.unrealized_pnl, signed=True)} "
            f"| {format_percent(category.weight_pct)} "
            f"| {cat_flag} |"
        )
    lines.append("")

    # 4. 各標的明細與占比排序表
    lines.append("## 四、各標的明細與占比排序")
    lines.append("")
    if not summary.holdings:
        lines.append("目前無任何部位資料。")
    else:
        lines.append(
            "| 類型 | 代號 | 名稱 | 數量／金額 | 均價 | 現價 | 成本 | 市值／淨值影響 | 未實現損益 | 報酬率 | 占比 | 集中度標示 | 備註 |"
        )
        lines.append(
            "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- | :--- |"
        )
        for item in summary.holdings:
            holding = item.holding
            type_label = CATEGORY_LABELS_ZH.get(holding.asset_type, holding.asset_type)
            holding_flag = (
                f"超過 {format_percent(SINGLE_HOLDING_THRESHOLD_PCT)}"
                if item.is_concentrated
                else "—"
            )
            note_text = _escape_md_cell(holding.note) if holding.note else "—"
            lines.append(
                f"| {_escape_md_cell(type_label)} "
                f"| {_escape_md_cell(holding.symbol)} "
                f"| {_escape_md_cell(holding.name)} "
                f"| {_format_quantity(holding.quantity)} "
                f"| {format_amount(holding.avg_cost)} "
                f"| {format_amount(holding.current_price)} "
                f"| {format_amount(item.cost_basis)} "
                f"| {format_amount(item.net_value_impact)} "
                f"| {format_amount(item.unrealized_pnl, signed=True)} "
                f"| {format_percent(item.return_rate_pct, signed=True)} "
                f"| {format_percent(item.weight_pct)} "
                f"| {holding_flag} "
                f"| {note_text} |"
            )
    lines.append("")

    # 5. 配息日曆估算表
    lines.append("## 五、配息日曆估算")
    lines.append("")
    if not summary.dividend_calendar:
        lines.append("目前無預估配息之標的（所有標的預估配息金額皆為 0）。")
    else:
        lines.append(
            "| 除息日 | 代號 | 名稱 | 類型 | 持有股數 | 每股配息 | 預估配息金額 |"
        )
        lines.append("| :--- | :--- | :--- | :--- | ---: | ---: | ---: |")
        for event in summary.dividend_calendar:
            date_str = (
                event.ex_dividend_date.isoformat()
                if event.ex_dividend_date is not None
                else "未定"
            )
            type_label = CATEGORY_LABELS_ZH.get(event.asset_type, event.asset_type)
            lines.append(
                f"| {date_str} "
                f"| {_escape_md_cell(event.symbol)} "
                f"| {_escape_md_cell(event.name)} "
                f"| {_escape_md_cell(type_label)} "
                f"| {_format_quantity(event.quantity)} "
                f"| {format_amount(event.dividend_per_share)} "
                f"| {format_amount(event.estimated_dividend)} |"
            )
        lines.append("")
        lines.append(
            f"**預估配息總計：{format_amount(summary.total_estimated_dividend)}**"
        )
    lines.append("")

    return "\n".join(lines)


def write_summary_markdown(
    summary: PortfolioSummary, output_path: str | Path
) -> Path:
    """Write the rendered Markdown summary report to disk as UTF-8."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = render_summary_markdown(summary)
    path.write_text(content, encoding="utf-8")
    return path


def write_summary_csv(summary: PortfolioSummary, output_path: str | Path) -> Path:
    """Write detailed per-holding portfolio metrics to CSV as UTF-8."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    concentrated_categories = {
        category.asset_type
        for category in summary.categories
        if category.is_concentrated
    }

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(SUMMARY_CSV_COLUMNS)
        for item in summary.holdings:
            holding = item.holding
            flags: list[str] = []
            if item.is_concentrated:
                flags.append(
                    f"單一標的>{format_percent(SINGLE_HOLDING_THRESHOLD_PCT)}"
                )
            if holding.asset_type in concentrated_categories:
                flags.append(f"同類型>{format_percent(CATEGORY_THRESHOLD_PCT)}")

            writer.writerow(
                [
                    holding.asset_type,
                    holding.symbol,
                    holding.name,
                    _format_decimal_plain(holding.quantity),
                    _format_decimal_plain(holding.avg_cost),
                    _format_decimal_plain(holding.current_price),
                    _format_decimal_plain(item.cost_basis),
                    _format_decimal_plain(item.market_value),
                    _format_decimal_plain(item.net_value_impact),
                    _format_decimal_plain(item.unrealized_pnl),
                    _format_percent_csv(item.return_rate_pct),
                    _format_percent_csv(item.weight_pct),
                    _format_decimal_plain(holding.dividend_per_share),
                    _format_decimal_plain(item.estimated_dividend),
                    (
                        holding.ex_dividend_date.isoformat()
                        if holding.ex_dividend_date is not None
                        else ""
                    ),
                    ";".join(flags),
                    holding.note,
                ]
            )

    return path
