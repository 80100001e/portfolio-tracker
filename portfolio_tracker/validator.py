"""CSV loading and strict input validation for portfolio_tracker."""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import cast

from .models import (
    REQUIRED_COLUMNS,
    VALID_TYPES,
    AssetType,
    Holding,
    PortfolioValidationError,
    ValidationIssue,
)

_DECIMAL_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_ONE = Decimal("1")
_ZERO = Decimal("0")


def _is_blank_row(raw_row: list[str]) -> bool:
    """Return True for physically blank or whitespace-only lines without CSV delimiters."""
    return not raw_row or (len(raw_row) == 1 and raw_row[0].strip() == "")


def _parse_finite_decimal(raw_value: str) -> Decimal | None:
    """Parse a strict finite ASCII decimal string; return None on invalid input."""
    cleaned = raw_value.strip()
    if not cleaned or not _DECIMAL_RE.fullmatch(cleaned):
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    if value == _ZERO:
        return _ZERO
    return value


def _validate_header(header_row: list[str] | None) -> dict[str, int]:
    """Validate CSV header row and return mapping from column name to index."""
    if header_row is None or all(col.strip() == "" for col in header_row):
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=1,
                    column="header",
                    message="標題列不可為空，必須包含全部必要欄位。",
                )
            ]
        )

    headers = [col.strip() for col in header_row]
    header_issues: list[ValidationIssue] = []

    header_set = set(headers)
    for required_col in REQUIRED_COLUMNS:
        if required_col not in header_set:
            header_issues.append(
                ValidationIssue(
                    row_number=1,
                    column=required_col,
                    message=f"缺少必要欄位「{required_col}」。",
                )
            )

    seen: set[str] = set()
    for idx, col_name in enumerate(headers, start=1):
        if not col_name:
            header_issues.append(
                ValidationIssue(
                    row_number=1,
                    column=f"column_{idx}",
                    message=f"第 {idx} 個標題欄位名稱不可為空。",
                )
            )
        elif col_name in seen:
            header_issues.append(
                ValidationIssue(
                    row_number=1,
                    column=col_name,
                    message=f"標題列包含重複欄位「{col_name}」。",
                )
            )
        else:
            seen.add(col_name)

    if header_issues:
        raise PortfolioValidationError(header_issues)

    return {name: idx for idx, name in enumerate(headers)}


def _validate_row(
    row_number: int,
    raw_row: list[str],
    headers: list[str],
    col_index: dict[str, int],
    issues: list[ValidationIssue],
) -> Holding | None:
    """Validate a single non-blank CSV data row and append any issues."""
    expected_count = len(headers)
    actual_count = len(raw_row)
    if actual_count < expected_count:
        missing_cols = headers[actual_count:]
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column=",".join(missing_cols),
                message=(
                    f"欄位數不足：預期 {expected_count} 欄，實際 {actual_count} 欄，"
                    f"缺少欄位：{', '.join(missing_cols)}。"
                ),
            )
        )
        return None

    if actual_count > expected_count:
        extra_values = raw_row[expected_count:]
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="extra_columns",
                message=(
                    f"欄位數過多：預期 {expected_count} 欄，實際 {actual_count} 欄，"
                    f"多出 {actual_count - expected_count} 欄"
                    f"（{', '.join(repr(v) for v in extra_values)}）；"
                    "若欄位文字包含逗號請以雙引號包覆。"
                ),
            )
        )
        return None

    issue_start = len(issues)

    # 1. type
    raw_type_original = raw_row[col_index["type"]].strip()
    raw_type = raw_type_original.lower()
    asset_type: AssetType | None = None
    if not raw_type:
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="type",
                message="必填欄位不可為空。",
            )
        )
    elif raw_type not in VALID_TYPES:
        allowed = ", ".join(sorted(VALID_TYPES))
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="type",
                message=f"無效的類型「{raw_type_original}」，僅支援：{allowed}。",
            )
        )
    else:
        asset_type = cast(AssetType, raw_type)

    # 2. symbol
    symbol = raw_row[col_index["symbol"]].strip()
    if not symbol:
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="symbol",
                message="必填欄位不可為空。",
            )
        )

    # 3. name
    name = raw_row[col_index["name"]].strip()
    if not name:
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="name",
                message="必填欄位不可為空。",
            )
        )

    # 4. quantity
    raw_qty = raw_row[col_index["quantity"]].strip()
    quantity: Decimal | None = None
    if not raw_qty:
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="quantity",
                message="必填欄位不可為空。",
            )
        )
    else:
        quantity = _parse_finite_decimal(raw_qty)
        if quantity is None:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="quantity",
                    message=f"數字格式錯誤：「{raw_qty}」不是合法的有限數字。",
                )
            )
        elif asset_type == "cash":
            if quantity < _ZERO:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="quantity",
                        message=f"現金（cash）金額不可為負數（目前為 {quantity}），必須大於或等於 0。",
                    )
                )
        elif asset_type == "loan":
            if quantity < _ZERO:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="quantity",
                        message=(
                            f"負債（loan）金額不可為負數（目前為 {quantity}）；"
                            "負債金額請填正數，程式會自動以負值計入淨值。"
                        ),
                    )
                )
            elif quantity == _ZERO:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="quantity",
                        message="負債（loan）金額必須大於 0；負債金額請填正數，程式會自動以負值計入淨值。",
                    )
                )
        elif asset_type in ("etf", "fund"):
            if quantity <= _ZERO:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="quantity",
                        message=f"類型「{asset_type}」的數量必須大於 0（目前為 {quantity}）。",
                    )
                )
        elif quantity < _ZERO:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="quantity",
                    message=f"數量不可為負數（目前為 {quantity}）。",
                )
            )

    # 5. avg_cost
    raw_avg_cost = raw_row[col_index["avg_cost"]].strip()
    avg_cost: Decimal | None = None
    if not raw_avg_cost:
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="avg_cost",
                message="必填欄位不可為空。",
            )
        )
    else:
        avg_cost = _parse_finite_decimal(raw_avg_cost)
        if avg_cost is None:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="avg_cost",
                    message=f"數字格式錯誤：「{raw_avg_cost}」不是合法的有限數字。",
                )
            )
        elif asset_type in ("cash", "loan"):
            if avg_cost != _ONE:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="avg_cost",
                        message=f"類型「{asset_type}」的 avg_cost 必須等於 1（目前為 {avg_cost}）。",
                    )
                )
        elif avg_cost < _ZERO:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="avg_cost",
                    message=f"平均成本不可為負數（目前為 {avg_cost}），必須大於或等於 0。",
                )
            )

    # 6. current_price
    raw_current_price = raw_row[col_index["current_price"]].strip()
    current_price: Decimal | None = None
    if not raw_current_price:
        issues.append(
            ValidationIssue(
                row_number=row_number,
                column="current_price",
                message="必填欄位不可為空。",
            )
        )
    else:
        current_price = _parse_finite_decimal(raw_current_price)
        if current_price is None:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="current_price",
                    message=f"數字格式錯誤：「{raw_current_price}」不是合法的有限數字。",
                )
            )
        elif asset_type in ("cash", "loan"):
            if current_price != _ONE:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="current_price",
                        message=f"類型「{asset_type}」的 current_price 必須等於 1（目前為 {current_price}）。",
                    )
                )
        elif current_price < _ZERO:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="current_price",
                    message=f"現價不可為負數（目前為 {current_price}），必須大於或等於 0。",
                )
            )

    # 7. dividend_per_share (optional, default 0)
    raw_dividend = raw_row[col_index["dividend_per_share"]].strip()
    dividend_per_share: Decimal | None = _ZERO
    if raw_dividend:
        dividend_per_share = _parse_finite_decimal(raw_dividend)
        if dividend_per_share is None:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="dividend_per_share",
                    message=f"數字格式錯誤：「{raw_dividend}」不是合法的有限數字。",
                )
            )
        elif dividend_per_share < _ZERO:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="dividend_per_share",
                    message=f"每股配息不可為負數（目前為 {dividend_per_share}），必須大於或等於 0。",
                )
            )
        elif asset_type == "loan" and dividend_per_share > _ZERO:
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="dividend_per_share",
                    message=(
                        f"負債（loan）不可填寫大於 0 的每股配息（目前為 {dividend_per_share}），"
                        "請填 0 或留空。"
                    ),
                )
            )

    # 8. ex_dividend_date (optional, strict YYYY-MM-DD)
    raw_date = raw_row[col_index["ex_dividend_date"]].strip()
    ex_dividend_date: date | None = None
    if raw_date:
        if len(raw_date) != 10 or not _DATE_RE.fullmatch(raw_date):
            issues.append(
                ValidationIssue(
                    row_number=row_number,
                    column="ex_dividend_date",
                    message=f"日期格式錯誤：「{raw_date}」必須嚴格符合 YYYY-MM-DD 格式。",
                )
            )
        else:
            try:
                ex_dividend_date = date.fromisoformat(raw_date)
            except ValueError:
                issues.append(
                    ValidationIssue(
                        row_number=row_number,
                        column="ex_dividend_date",
                        message=f"無效的西曆日期：「{raw_date}」。",
                    )
                )

    # 9. note (optional)
    note = raw_row[col_index["note"]].strip()

    if len(issues) > issue_start:
        return None

    assert asset_type is not None
    assert quantity is not None
    assert avg_cost is not None
    assert current_price is not None
    assert dividend_per_share is not None

    return Holding(
        row_number=row_number,
        asset_type=asset_type,
        symbol=symbol,
        name=name,
        quantity=quantity,
        avg_cost=avg_cost,
        current_price=current_price,
        dividend_per_share=dividend_per_share,
        ex_dividend_date=ex_dividend_date,
        note=note,
    )


def parse_holdings_csv(text: str) -> list[Holding]:
    """Parse and validate CSV text into a list of Holding objects.

    Raises PortfolioValidationError containing all discovered ValidationIssues
    with 1-based CSV row numbers and column names.
    """
    if text.startswith("\ufeff"):
        text = text[1:]

    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header_row = next(reader, None)
    except csv.Error as exc:
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=1,
                    column="header",
                    message=f"CSV 標題列解析失敗：{exc}",
                )
            ]
        ) from None

    col_index = _validate_header(header_row)
    assert header_row is not None
    headers = [col.strip() for col in header_row]

    holdings: list[Holding] = []
    issues: list[ValidationIssue] = []
    data_row_count = 0

    while True:
        row_number = reader.line_num + 1
        try:
            raw_row = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            issues.append(
                ValidationIssue(
                    row_number=max(reader.line_num, row_number),
                    column="row",
                    message=f"CSV 語法解析失敗：{exc}",
                )
            )
            break

        if _is_blank_row(raw_row):
            continue

        data_row_count += 1
        holding = _validate_row(row_number, raw_row, headers, col_index, issues)
        if holding is not None:
            holdings.append(holding)

    if data_row_count == 0 and not issues:
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=2,
                    column="row",
                    message="CSV 僅包含標題列，缺少任何持倉或負債資料列。",
                )
            ]
        )

    if issues:
        raise PortfolioValidationError(issues)

    return holdings


def load_and_validate_holdings(csv_path: str | Path) -> list[Holding]:
    """Read a UTF-8 / UTF-8-BOM CSV file and return validated Holding records."""
    path = Path(csv_path)
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            text = handle.read()
    except FileNotFoundError:
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=1,
                    column="file",
                    message=f"找不到指定的 CSV 檔案：{path}",
                )
            ]
        ) from None
    except IsADirectoryError:
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=1,
                    column="file",
                    message=f"指定路徑為目錄而非 CSV 檔案：{path}",
                )
            ]
        ) from None
    except UnicodeDecodeError as exc:
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=1,
                    column="file",
                    message=f"CSV 檔案無法以 UTF-8 編碼讀取：{exc}",
                )
            ]
        ) from None
    except OSError as exc:
        raise PortfolioValidationError(
            [
                ValidationIssue(
                    row_number=1,
                    column="file",
                    message=f"無法讀取 CSV 檔案（{path}）：{exc}",
                )
            ]
        ) from None

    return parse_holdings_csv(text)
