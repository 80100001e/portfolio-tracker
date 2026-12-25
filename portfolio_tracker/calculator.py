"""Portfolio calculation and concentration-alert logic using Python stdlib only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from .models import (
    ASSET_TYPES,
    CATEGORY_LABELS_ZH,
    CATEGORY_ORDER,
    CATEGORY_THRESHOLD_PCT,
    SINGLE_HOLDING_THRESHOLD_PCT,
    AssetType,
    CategoryBreakdown,
    ConcentrationWarning,
    DividendEvent,
    Holding,
    HoldingMetrics,
    PortfolioSummary,
)

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_ONE_DECIMAL = Decimal("0.1")
_ASSET_TYPE_SET: frozenset[AssetType] = frozenset(ASSET_TYPES)
_INVESTMENT_TYPE_SET: frozenset[AssetType] = frozenset({"etf", "fund"})


def _negate_non_zero(value: Decimal) -> Decimal:
    """Negate a Decimal while avoiding negative zero (-0)."""
    return -value if value != _ZERO else _ZERO


def _format_pct_1dp(value: Decimal) -> str:
    """Format a percentage value with 1 decimal place using ROUND_HALF_UP."""
    rounded = value.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)
    if rounded == _ZERO:
        rounded = Decimal("0.0")
    return f"{rounded:.1f}"


def _holding_sort_key(metrics: HoldingMetrics) -> tuple[int, Decimal, Decimal, str, int]:
    """Sort assets by weight desc, market_value desc, symbol asc; loans after by market_value desc, symbol asc."""
    if metrics.holding.asset_type == "loan":
        return (1, _ZERO, -metrics.market_value, metrics.holding.symbol, metrics.holding.row_number)
    return (0, -metrics.weight_pct, -metrics.market_value, metrics.holding.symbol, metrics.holding.row_number)


def _dividend_sort_key(event: DividendEvent) -> tuple[int, date, str]:
    """Sort dividend events by ex_dividend_date asc (None last), then symbol asc."""
    if event.ex_dividend_date is None:
        return (1, date.max, event.symbol)
    return (0, event.ex_dividend_date, event.symbol)


def analyze_portfolio(holdings: list[Holding]) -> PortfolioSummary:
    """Calculate portfolio metrics, category weights, dividend calendar, and concentration alerts."""
    raw_items: list[tuple[Holding, Decimal, Decimal, Decimal, Decimal, Decimal, Decimal]] = []

    total_assets = _ZERO
    total_liabilities = _ZERO
    total_cost = _ZERO
    investment_market_value = _ZERO
    investment_cost = _ZERO

    for holding in holdings:
        cost_basis = holding.quantity * holding.avg_cost
        market_value = holding.quantity * holding.current_price

        if holding.asset_type in _ASSET_TYPE_SET:
            net_value_impact = market_value
            unrealized_pnl = market_value - cost_basis
            return_rate_pct = (
                (unrealized_pnl / cost_basis * _HUNDRED) if cost_basis != _ZERO else _ZERO
            )
            estimated_dividend = holding.quantity * holding.dividend_per_share

            total_assets += market_value
            total_cost += cost_basis
            if holding.asset_type in _INVESTMENT_TYPE_SET:
                investment_market_value += market_value
                investment_cost += cost_basis
        else:
            net_value_impact = _negate_non_zero(market_value)
            unrealized_pnl = _ZERO
            return_rate_pct = _ZERO
            estimated_dividend = _ZERO

            total_liabilities += market_value

        raw_items.append(
            (
                holding,
                cost_basis,
                market_value,
                net_value_impact,
                unrealized_pnl,
                return_rate_pct,
                estimated_dividend,
            )
        )

    net_worth = total_assets - total_liabilities
    total_unrealized_pnl = total_assets - total_cost
    total_return_rate_pct = (
        (total_unrealized_pnl / total_cost * _HUNDRED) if total_cost != _ZERO else _ZERO
    )
    investment_return_rate_pct = (
        (total_unrealized_pnl / investment_cost * _HUNDRED) if investment_cost != _ZERO else _ZERO
    )

    holding_metrics: list[HoldingMetrics] = []
    for (
        holding,
        cost_basis,
        market_value,
        net_value_impact,
        unrealized_pnl,
        return_rate_pct,
        estimated_dividend,
    ) in raw_items:
        is_asset = holding.asset_type in _ASSET_TYPE_SET
        if total_assets == _ZERO:
            weight_pct = _ZERO
        elif is_asset:
            weight_pct = market_value / total_assets * _HUNDRED
        else:
            weight_pct = _negate_non_zero(market_value / total_assets * _HUNDRED)

        is_concentrated = (
            is_asset
            and total_assets > _ZERO
            and weight_pct > SINGLE_HOLDING_THRESHOLD_PCT
        )

        holding_metrics.append(
            HoldingMetrics(
                holding=holding,
                cost_basis=cost_basis,
                market_value=market_value,
                net_value_impact=net_value_impact,
                unrealized_pnl=unrealized_pnl,
                return_rate_pct=return_rate_pct,
                weight_pct=weight_pct,
                estimated_dividend=estimated_dividend,
                is_concentrated=is_concentrated,
            )
        )

    holding_metrics.sort(key=_holding_sort_key)

    concentration_warnings: list[ConcentrationWarning] = []
    for item in holding_metrics:
        if item.is_concentrated:
            h = item.holding
            target_label = f"{h.symbol}（{h.name}）"
            message_zh = (
                f"單一標的 {target_label}占總資產 {_format_pct_1dp(item.weight_pct)}%，"
                f"已超過 {_format_pct_1dp(SINGLE_HOLDING_THRESHOLD_PCT)}% 門檻（僅為集中度標示）。"
            )
            concentration_warnings.append(
                ConcentrationWarning(
                    scope="single_holding",
                    target_key=h.symbol,
                    target_label=target_label,
                    actual_pct=item.weight_pct,
                    threshold_pct=SINGLE_HOLDING_THRESHOLD_PCT,
                    message_zh=message_zh,
                )
            )

    grouped_by_type: dict[AssetType, list[HoldingMetrics]] = {
        asset_type: [] for asset_type in CATEGORY_ORDER
    }
    for item in holding_metrics:
        grouped_by_type[item.holding.asset_type].append(item)

    categories: list[CategoryBreakdown] = []
    for asset_type in CATEGORY_ORDER:
        items = grouped_by_type[asset_type]
        label_zh = CATEGORY_LABELS_ZH[asset_type]
        cat_cost = sum((m.cost_basis for m in items), _ZERO)
        cat_market = sum((m.market_value for m in items), _ZERO)
        cat_net = sum((m.net_value_impact for m in items), _ZERO)
        cat_pnl = sum((m.unrealized_pnl for m in items), _ZERO)

        is_asset_category = asset_type in _ASSET_TYPE_SET
        if total_assets == _ZERO:
            cat_weight_pct = _ZERO
        elif is_asset_category:
            cat_weight_pct = cat_market / total_assets * _HUNDRED
        else:
            cat_weight_pct = _negate_non_zero(cat_market / total_assets * _HUNDRED)

        cat_concentrated = (
            is_asset_category
            and total_assets > _ZERO
            and cat_weight_pct > CATEGORY_THRESHOLD_PCT
        )

        categories.append(
            CategoryBreakdown(
                asset_type=asset_type,
                label_zh=label_zh,
                count=len(items),
                cost_basis=cat_cost,
                market_value=cat_market,
                net_value_impact=cat_net,
                unrealized_pnl=cat_pnl,
                weight_pct=cat_weight_pct,
                is_concentrated=cat_concentrated,
            )
        )

        if cat_concentrated:
            message_zh = (
                f"{label_zh} 類型合計占總資產 {_format_pct_1dp(cat_weight_pct)}%，"
                f"已超過 {_format_pct_1dp(CATEGORY_THRESHOLD_PCT)}% 門檻（僅為集中度標示）。"
            )
            concentration_warnings.append(
                ConcentrationWarning(
                    scope="category",
                    target_key=asset_type,
                    target_label=label_zh,
                    actual_pct=cat_weight_pct,
                    threshold_pct=CATEGORY_THRESHOLD_PCT,
                    message_zh=message_zh,
                )
            )

    dividend_calendar: list[DividendEvent] = [
        DividendEvent(
            ex_dividend_date=item.holding.ex_dividend_date,
            symbol=item.holding.symbol,
            name=item.holding.name,
            asset_type=item.holding.asset_type,
            quantity=item.holding.quantity,
            dividend_per_share=item.holding.dividend_per_share,
            estimated_dividend=item.estimated_dividend,
        )
        for item in holding_metrics
        if item.estimated_dividend > _ZERO
    ]
    dividend_calendar.sort(key=_dividend_sort_key)

    total_estimated_dividend = sum(
        (event.estimated_dividend for event in dividend_calendar), _ZERO
    )

    return PortfolioSummary(
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        net_worth=net_worth,
        total_cost=total_cost,
        investment_market_value=investment_market_value,
        investment_cost=investment_cost,
        total_unrealized_pnl=total_unrealized_pnl,
        total_return_rate_pct=total_return_rate_pct,
        investment_return_rate_pct=investment_return_rate_pct,
        total_estimated_dividend=total_estimated_dividend,
        holdings=holding_metrics,
        categories=categories,
        dividend_calendar=dividend_calendar,
        concentration_warnings=concentration_warnings,
    )
