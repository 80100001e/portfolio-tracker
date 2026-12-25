# Portfolio Tracker（本機離線個人投資組合試算工具）

一款全程本機離線執行的個人資產與持股彙整工具，讀取手動維護的 CSV 持股檔，計算總資產市值、總負債、淨值、未實現損益、報酬率、標的與類別占比、配息日曆估算與集中度警示，並輸出台灣繁體中文報表 `summary.md` 與 `summary.csv`。

## 硬性邊界與安全設計

- **全程本機離線執行**：不連任何網路、不串券商或銀行 API、不自動抓價、不下單。價格由使用者手動更新於 CSV。
- **零敏感資料進版控**：不索取亦不寫入任何帳號、密碼或金鑰。Repo 僅提供假數字範例 [`holdings.example.csv`](holdings.example.csv)，真實持股檔 `holdings.csv` 與產出的 `summary.md`、`summary.csv` 均已列入 [`.gitignore`](.gitignore)。
- **零外部相依套件**：本專案選用 **Python 3 標準函式庫**（測試環境為 Python 3.12，僅使用 `argparse`、`csv`、`dataclasses`、`datetime`、`decimal`、`io`、`pathlib`、`re`、`sys`、`tempfile`、`typing`、`unittest` 等內建模組），不需 `pip install` 任何第三方套件。
- **集中度警示不提供投資建議**：超過門檻時僅客觀標示部位集中度，絕不提供任何買進、賣出或調倉建議。

## 技術選型說明

在 Python 標準函式庫與 Node 內建模組之間，本專案選用 **Python 3 標準函式庫**，理由如下：

1. 內建 `decimal.Decimal` 與 `ROUND_HALF_UP`，可避免金額與百分比運算產生二進位浮點數誤差。
2. 內建 `csv`、`datetime.date.fromisoformat`、`argparse` 與 `unittest`，可零相依完成嚴格 CSV 驗證、日期檢查與完整自動測試。

## Swarm 三路平行分工架構

本專案透過 Swarm 多代理平行開發完成：

- **Coordinator**：規劃介面契約、建立共用資料模型 `portfolio_tracker/models.py`、假數字範例 `holdings.example.csv`、`.gitignore`、CLI 入口 `portfolio_tracker/cli.py` 與 `README.md`，並負責最終整合驗收。
- **Agent A（CSV 讀取與輸入驗證）**：負責 `portfolio_tracker/validator.py`。實作 UTF-8 BOM 相容讀取、標題與欄位數檢查、型別／數值／日期嚴格驗證，發生錯誤時指出第幾列哪個欄位並立即停止，不產出半成品。
- **Agent B（計算邏輯與集中度警示）**：負責 `portfolio_tracker/calculator.py`。使用 `Decimal` 計算總資產市值、總負債、淨值、成本、未實現損益、報酬率、各標的占比排序、分類占比、配息日曆與集中度警示（單一標的 `> 40%`、同類型 `> 80%`）。
- **Agent C（報表輸出與自動測試）**：負責 `portfolio_tracker/reporter.py` 與 `tests/test_portfolio.py`。產出台灣繁體中文 `summary.md`（千分位金額、百分比一位小數）與 `summary.csv`，並撰寫完整自動測試套件。

## 快速開始

### 1. 用假數字範例檔試跑

```bash
python3 -m portfolio_tracker --input holdings.example.csv --md-out summary.md --csv-out summary.csv
```

執行後會在本機目錄產出 `summary.md` 與 `summary.csv`（皆被 `.gitignore` 排除，不會進入 Git 追蹤）。

### 2. 使用自己的真實持股檔（僅存本機）

```bash
cp holdings.example.csv holdings.csv
# 手動編輯 holdings.csv 更新持股與最新價格
python3 -m portfolio_tracker
```

預設讀取 `holdings.csv`，並輸出至 `summary.md` 與 `summary.csv`。

## 輸入格式說明（`holdings.csv`）

必要欄位（共 9 欄）：

```csv
type,symbol,name,quantity,avg_cost,current_price,dividend_per_share,ex_dividend_date,note
```

| 欄位 | 必填 | 格式與規則說明 |
| :--- | :---: | :--- |
| `type` | 是 | 僅接受 `etf`、`fund`、`cash`、`loan`（大小寫皆可，自動轉小寫） |
| `symbol` | 是 | 標的代號（如 `0050`、`CASH-TWD`、`LOAN-HOME`） |
| `name` | 是 | 標的名稱 |
| `quantity` | 是 | 股數或單位數；`cash` 與 `loan` 填金額（`etf`/`fund`/`loan` 須 `> 0`，`cash` 須 `>= 0`；`loan` 填正數金額，程式自動以負值計入淨值） |
| `avg_cost` | 是 | 平均成本（`>= 0`）；`cash` 與 `loan` 必須填 `1` |
| `current_price` | 是 | 手動更新之最新現價（`>= 0`）；`cash` 與 `loan` 必須填 `1` |
| `dividend_per_share` | 否 | 每股／每單位預估配息（空白視為 `0`，須 `>= 0`；`loan` 不可大於 `0`） |
| `ex_dividend_date` | 否 | 除息日，須為標準 `YYYY-MM-DD` 合法日期（無配息可留空） |
| `note` | 否 | 備註（例如貸款月還款金額）；若內容含逗號請以雙引號包覆，例如 `"月還款 15,000 元"` |

> 驗證失敗時（缺欄、欄位數不符、數字或日期格式錯誤等），程式會於 stderr 列出所有「第 X 列 欄位「Y」」錯誤原因並以非零代碼結束，且**不會建立或覆蓋任何輸出檔**。

## 計算規則與集中度警示

- **總資產市值**：所有 `etf`、`fund`、`cash` 之 `quantity × current_price` 總和。
- **總負債與淨值**：所有 `loan` 之金額以負值計入淨值；`總淨值 = 總資產市值 − 總負債`。
- **總成本與未實現損益**：
  - `總成本（含現金）` = 所有資產類（`etf`、`fund`、`cash`）之 `quantity × avg_cost` 總和。
  - `未實現損益` = `總資產市值 − 總成本（含現金）`（因現金成本與現值皆為 1:1，損益為 0）。
  - 報表同時呈現「整體報酬率（含現金）」與「投資部位報酬率（ETF + 基金）」。
- **占比計算**：以「總資產市值」為分母；正資產類別（ETF、基金、現金）占比總和為 `100.0%`，負債以負百分比呈現（負債占總資產比）。
- **配息日曆估算**：僅納入 `quantity × dividend_per_share > 0` 之標的，依 `ex_dividend_date` 由早到晚排序（未填日期排最後）。
- **集中度警示（僅客觀標示，不提供買賣建議）**：
  - 單一資產標的占總資產 **超過 `40.0%`**（嚴格大於，剛好 `40.0%` 不觸發）時標示。
  - 同類型資產（ETF／基金／現金）合計占總資產 **超過 `80.0%`**（嚴格大於，剛好 `80.0%` 不觸發）時標示。

## 自動測試

### 測試指令

```bash
python3 -m unittest discover -s tests -v
```

### 實際測試輸出

```text
test_above_40_percent_single_holding_triggers (test_portfolio.TestConcentrationThresholds.test_above_40_percent_single_holding_triggers) ... ok
test_above_80_percent_category_triggers_without_advice_words (test_portfolio.TestConcentrationThresholds.test_above_80_percent_category_triggers_without_advice_words) ... ok
test_exact_40_percent_single_holding_does_not_trigger (test_portfolio.TestConcentrationThresholds.test_exact_40_percent_single_holding_does_not_trigger) ... ok
test_exact_80_percent_category_does_not_trigger (test_portfolio.TestConcentrationThresholds.test_exact_80_percent_category_does_not_trigger) ... ok
test_dividend_sorting_undated_last_and_zero_excluded (test_portfolio.TestDividendCalendar.test_dividend_sorting_undated_last_and_zero_excluded) ... ok
test_no_dividends_renders_clear_message (test_portfolio.TestDividendCalendar.test_no_dividends_renders_clear_message) ... ok
test_example_csv_reconciliation_and_outputs (test_portfolio.TestExamplePortfolioEndToEnd.test_example_csv_reconciliation_and_outputs) ... ok
test_format_amount_rounding_and_separators (test_portfolio.TestFormattingHelpers.test_format_amount_rounding_and_separators) ... ok
test_format_percent_rounding_and_sign (test_portfolio.TestFormattingHelpers.test_format_percent_rounding_and_sign) ... ok
test_multiple_loans_negative_net_worth_and_note_preservation (test_portfolio.TestLiabilitiesAndNegativeNetWorth.test_multiple_loans_negative_net_worth_and_note_preservation) ... ok
test_markdown_sections_and_csv_schema (test_portfolio.TestReporterStandalone.test_markdown_sections_and_csv_schema) ... ok
test_blank_required_fields (test_portfolio.TestValidationErrors.test_blank_required_fields) ... ok
test_cash_and_loan_price_must_be_one (test_portfolio.TestValidationErrors.test_cash_and_loan_price_must_be_one) ... ok
test_cli_succeeds_on_example_csv (test_portfolio.TestValidationErrors.test_cli_succeeds_on_example_csv) ... ok
test_insufficient_columns_in_row (test_portfolio.TestValidationErrors.test_insufficient_columns_in_row) ... ok
test_invalid_date_formats (test_portfolio.TestValidationErrors.test_invalid_date_formats) ... ok
test_invalid_number_format_and_negative_values (test_portfolio.TestValidationErrors.test_invalid_number_format_and_negative_values) ... ok
test_invalid_type (test_portfolio.TestValidationErrors.test_invalid_type) ... ok
test_missing_header_column_reports_column_name (test_portfolio.TestValidationErrors.test_missing_header_column_reports_column_name) ... ok
test_utf8_bom_csv_loading (test_portfolio.TestValidationErrors.test_utf8_bom_csv_loading) ... ok
test_validation_failure_produces_no_output_files (test_portfolio.TestValidationErrors.test_validation_failure_produces_no_output_files) ... ok

----------------------------------------------------------------------
Ran 21 tests in 0.007s

OK
```
