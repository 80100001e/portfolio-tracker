"""Shared data models, constants, and exceptions for portfolio_tracker."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

AssetType = Literal["etf", "fund", "cash", "loan"]

REQUIRED_COLUMNS: tuple[str, ...] = (
    "type",
    "symbol",
    "name",
    "quantity",
    "avg_cost",
    "current_price",
    "dividend_per_share",
    "ex_dividend_date",
    "note",
)

VALID_TYPES: frozenset[str] = frozenset({"etf", "fund", "cash", "loan"})

ASSET_TYPES: tuple[AssetType, ...] = ("etf", "fund", "cash")
CATEGORY_ORDER: tuple[AssetType, ...] = ("etf", "fund", "cash", "loan")

CATEGORY_LABELS_ZH: dict[AssetType, str] = {
    "etf": "ETF",
    "fund": "基金",
    "cash": "現金",
    "loan": "負債",
}

SINGLE_HOLDING_THRESHOLD_PCT = Decimal("40")
CATEGORY_THRESHOLD_PCT = Decimal("80")


@dataclass(frozen=True)
class ValidationIssue:
    """Single CSV validation error bound to a row number and column."""

    row_number: int  # 1-based CSV line number (1 = header, >=2 = data row)
    column: str
    message: str

    def format_zh(self) -> str:
        if self.row_number == 1:
            return f"第 1 列（標題列）欄位「{self.column}」：{self.message}"
        return f"第 {self.row_number} 列 欄位「{self.column}」：{self.message}"


class PortfolioValidationError(ValueError):
    """Raised when holdings CSV fails structural or field validation."""

    def __init__(self, issues: list[ValidationIssue], message: str | None = None) -> None:
        self.issues = list(issues)
        if message is None:
            lines = ["輸入 CSV 驗證失敗，已停止執行（未產出任何輸出檔）："]
            lines.extend(f"- {issue.format_zh()}" for issue in self.issues)
            message = "\n".join(lines)
        super().__init__(message)


@dataclass(frozen=True)
class Holding:
    """Validated holding or liability record loaded from CSV."""

    row_number: int
    asset_type: AssetType
    symbol: str
    name: str
    quantity: Decimal
    avg_cost: Decimal
    current_price: Decimal
    dividend_per_share: Decimal
    ex_dividend_date: date | None
    note: str = ""


@dataclass(frozen=True)
class HoldingMetrics:
    """Calculated metrics for a single holding or liability."""

    holding: Holding
    cost_basis: Decimal
    market_value: Decimal  # Non-negative gross value (loan amount for loan)
    net_value_impact: Decimal  # Positive for assets, negative for loan
    unrealized_pnl: Decimal  # market_value - cost_basis (0 for cash & loan)
    return_rate_pct: Decimal  # Percentage value, e.g. Decimal("12.5") for 12.5%
    weight_pct: Decimal  # Share of total_assets (negative ratio for loan)
    estimated_dividend: Decimal
    is_concentrated: bool = False  # True if single asset holding > 40%


@dataclass(frozen=True)
class CategoryBreakdown:
    """Aggregated totals and share for one asset/liability type."""

    asset_type: AssetType
    label_zh: str
    count: int
    cost_basis: Decimal
    market_value: Decimal  # Gross amount
    net_value_impact: Decimal  # Positive for assets, negative for loan
    unrealized_pnl: Decimal
    weight_pct: Decimal  # Share of total_assets (negative ratio for loan)
    is_concentrated: bool = False  # True if asset category > 80%


@dataclass(frozen=True)
class DividendEvent:
    """Estimated dividend payout entry for the dividend calendar."""

    ex_dividend_date: date | None
    symbol: str
    name: str
    asset_type: AssetType
    quantity: Decimal
    dividend_per_share: Decimal
    estimated_dividend: Decimal


@dataclass(frozen=True)
class ConcentrationWarning:
    """Informational concentration alert (threshold flag only; no buy/sell advice)."""

    scope: Literal["single_holding", "category"]
    target_key: str  # symbol for single_holding, asset_type for category
    target_label: str
    actual_pct: Decimal
    threshold_pct: Decimal
    message_zh: str


@dataclass(frozen=True)
class PortfolioSummary:
    """Complete computed summary of a portfolio."""

    total_assets: Decimal  # Sum of market_value of etf + fund + cash
    total_liabilities: Decimal  # Non-negative sum of loan amounts
    net_worth: Decimal  # total_assets - total_liabilities
    total_cost: Decimal  # Sum of cost_basis of etf + fund + cash
    investment_market_value: Decimal  # Sum of market_value of etf + fund
    investment_cost: Decimal  # Sum of cost_basis of etf + fund
    total_unrealized_pnl: Decimal  # total_assets - total_cost
    total_return_rate_pct: Decimal  # total_unrealized_pnl / total_cost * 100
    investment_return_rate_pct: Decimal  # total_unrealized_pnl / investment_cost * 100
    total_estimated_dividend: Decimal
    holdings: list[HoldingMetrics] = field(default_factory=list)  # Assets sorted by weight desc, then loans
    categories: list[CategoryBreakdown] = field(default_factory=list)
    dividend_calendar: list[DividendEvent] = field(default_factory=list)
    concentration_warnings: list[ConcentrationWarning] = field(default_factory=list)
