# locator.py
import re
import time
import requests
from urllib.parse import urlparse
from pathlib import Path
from bs4 import BeautifulSoup
import pandas as pd
from io import BytesIO

HEADERS = {
    "User-Agent": "Billy Nehrkorn (10-K scraper) billy@example.com",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://www.sec.gov/",
}
SEC_SLEEP_S = 0.4

# Regex patterns for detecting years and dates in headers
YEAR_RE = re.compile(r'\b(?:19|20)\d{2}\b')  # Matches years like 1999, 2023, 2024
DATE_RE = re.compile(
    r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b',
    re.IGNORECASE)  # Matches dates like "December 31, 2023" or "12/31/2023"

# ----------------------------
# Statement titles / anchors
# ----------------------------
INCOME_TITLES = [
    "consolidated statements of operations",
    "consolidated statement of operations",
    "consolidated statements of income",
    "consolidated statement of income",
    "statements of earnings",
    "statement of earnings",
    # sometimes no "consolidated"
    "statements of operations",
    "statement of operations",
    "statements of income",
    "statement of income",
]

BALANCE_TITLES = [
    "consolidated balance sheets",
    "consolidated balance sheet",
    "balance sheets",
    "balance sheet",
    "statements of financial position",
    "statement of financial position",
]

CASHFLOW_TITLES = [
    "consolidated statements of cash flows",
    "consolidated statement of cash flows",
    "statements of cash flows",
    "statement of cash flows",
]

# ----------------------------
# Row keyword hints (first col) - EXPANDED BANKS
# ----------------------------
ROW_KEYWORDS = [
    # Revenue & Sales
    "revenue", "net sales", "sales", "total revenue", "total net sales", "net revenue",
    "gross sales", "product sales", "service revenue", "subscription revenue",
    "licensing revenue", "royalty revenue", "commission revenue", "rental revenue",
    "interest revenue", "dividend revenue", "other revenue", "total sales",

    # Costs & Expenses
    "cost of sales", "cost of goods sold", "cost of revenue", "cost of products sold",
    "cost of services", "operating expenses", "selling expenses", "general expenses",
    "administrative expenses", "research and development", "marketing expenses",
    "advertising expenses", "salaries and wages", "employee benefits", "depreciation",
    "amortization", "impairment", "restructuring", "acquisition costs",

    # Profit & Income
    "gross profit", "gross margin", "operating income", "operating profit",
    "income from operations", "earnings from operations", "operating margin",
    "income before taxes", "pretax income", "net income", "net earnings",
    "net profit", "comprehensive income", "attributable to shareholders",
    "attributable to common shareholders", "income attributable to",

    # Per Share Data
    "earnings per share", "diluted earnings per share", "basic earnings per share",
    "diluted", "basic", "weighted average shares", "shares outstanding",
    "dividends per share", "book value per share",

    # Other Income/Expense
    "interest income", "interest expense", "other income", "other expense",
    "foreign exchange", "gain on sale", "loss on sale", "investment income",
    "equity in earnings", "minority interest", "non-controlling interest",
    "income tax", "tax expense", "provision for taxes", "benefit for taxes"
]

BALANCE_ROW_KEYWORDS = [
    # Assets - Current
    "total assets", "assets", "current assets", "cash and cash equivalents",
    "cash", "short-term investments", "marketable securities", "accounts receivable",
    "trade receivables", "notes receivable", "allowance for doubtful accounts",
    "inventories", "raw materials", "work in process", "finished goods",
    "prepaid expenses", "prepaid assets", "other current assets",

    # Assets - Non-Current
    "non-current assets", "long-term assets", "property, plant and equipment",
    "property and equipment", "land", "buildings", "machinery", "equipment",
    "furniture and fixtures", "accumulated depreciation", "net property",
    "goodwill", "intangible assets", "patents", "trademarks", "copyrights",
    "customer relationships", "technology", "software", "licenses",
    "long-term investments", "investments in subsidiaries", "other assets",
    "deferred tax assets", "right-of-use assets", "lease assets",

    # Liabilities - Current
    "total liabilities", "liabilities", "current liabilities", "accounts payable",
    "trade payables", "accrued liabilities", "accrued expenses", "wages payable",
    "taxes payable", "interest payable", "dividends payable", "short-term debt",
    "current portion of long-term debt", "notes payable", "commercial paper",
    "other current liabilities", "deferred revenue", "unearned revenue",

    # Liabilities - Non-Current
    "non-current liabilities", "long-term liabilities", "long-term debt",
    "bonds payable", "notes payable", "mortgage payable", "lease liabilities",
    "pension obligations", "postretirement benefits", "deferred tax liabilities",
    "warranty reserves", "environmental reserves", "other long-term liabilities",

    # Equity
    "stockholders' equity", "shareholders' equity", "total equity", "equity",
    "common stock", "preferred stock", "additional paid-in capital",
    "paid-in capital", "capital surplus", "retained earnings", "accumulated deficit",
    "accumulated other comprehensive income", "treasury stock", "non-controlling interest",
    "total liabilities and equity", "total liabilities and stockholders' equity",
    "total liabilities and shareholders' equity"
]

CASHFLOW_ROW_KEYWORDS = [
    # Operating Activities
    "net cash", "cash flows from operating activities", "operating activities",
    "cash provided by operating activities", "cash used in operating activities",
    "net income", "net earnings", "adjustments to reconcile", "depreciation",
    "amortization", "impairment", "stock-based compensation", "share-based compensation",
    "deferred taxes", "provision for doubtful accounts", "inventory write-downs",
    "restructuring charges", "acquisition costs", "foreign exchange",

    # Working Capital Changes
    "changes in operating assets and liabilities", "accounts receivable",
    "inventories", "prepaid expenses", "accounts payable", "accrued liabilities",
    "deferred revenue", "other assets", "other liabilities", "working capital",

    # Investing Activities
    "cash flows from investing activities", "investing activities",
    "cash provided by investing activities", "cash used in investing activities",
    "purchases of property", "capital expenditures", "acquisitions",
    "purchases of investments", "sales of investments", "proceeds from sales",
    "proceeds from maturities", "business acquisitions", "asset sales",
    "investments in subsidiaries", "other investing activities",

    # Financing Activities
    "cash flows from financing activities", "financing activities",
    "cash provided by financing activities", "cash used in financing activities",
    "proceeds from debt", "repayments of debt", "net borrowings", "debt issuance",
    "repurchases of common stock", "share repurchases", "treasury stock purchases",
    "dividends paid", "dividend payments", "proceeds from stock issuance",
    "stock option exercises", "employee stock purchases", "financing costs",

    # Cash Position
    "cash and cash equivalents, beginning", "cash and cash equivalents, end",
    "beginning cash", "ending cash", "net increase in cash", "net decrease in cash",
    "effect of exchange rate changes", "supplemental cash flow information",
    "cash paid for interest", "cash paid for taxes", "non-cash investing"
]


# ----------------------------
# Fetch & basic utilities
# ----------------------------
def fetch_soup(url: str) -> BeautifulSoup:
    base = url.split("#", 1)[0]  # strip fragment
    r = requests.get(base, headers=HEADERS, timeout=30)
    r.raise_for_status()
    time.sleep(SEC_SLEEP_S)
    head = r.text[:1000].lower().lstrip()
    prefer_xml = head.startswith("<?xml") or "xmlns=" in head
    for parser in (("lxml-xml" if prefer_xml else "lxml"),
                   ("xml" if prefer_xml else "html.parser")):
        try:
            return BeautifulSoup(r.text, parser)
        except Exception:
            continue
    return BeautifulSoup(r.text, "html.parser")


def nearby_caption(tag, max_steps=8) -> str:
    txt = []
    cur = tag
    steps = 0
    while steps < max_steps:
        cur = cur.find_previous(string=False)
        if not cur:
            break
        t = cur.get_text(" ", strip=True)
        if t:
            txt.append(t)
        if len(" ".join(txt)) > 300:
            break
        steps += 1
    return " ".join(reversed(txt)).strip()


# ----------------------------
# Microsoft safeguard helpers
# ----------------------------
def in_toc_table(tag) -> bool:
    """Return True if the tag sits inside an 'Index to Financial Statements' table."""
    t = tag.find_parent("table")
    if not t:
        return False
    blob = t.get_text(" ", strip=True).lower()
    return ("index to financial statements" in blob) and ("page" in blob)


def ix_count(tbl) -> int:
    """Count inline XBRL numeric facts in a table (ix:nonFraction)."""
    return len(tbl.find_all(
        lambda x: getattr(x, "name", "") and x.name.lower().endswith("nonfraction")
    ))


def score_table(tbl, row_keywords=None) -> tuple[int, dict]:
    """Score a table as a candidate statement."""
    if row_keywords is None:
        row_keywords = ROW_KEYWORDS

    rows = tbl.find_all("tr")
    if not rows:
        return (0, {"reason": "no rows"})
    nrows = len(rows)
    ncols = max((len(r.find_all(["td", "th"])) for r in rows), default=0)

    first_col_hits = 0
    for r in rows[: min(30, nrows)]:
        cells = r.find_all(["td", "th"])
        if not cells:
            continue
        left = cells[0].get_text(" ", strip=True).lower()
        if any(k in left for k in row_keywords):
            first_col_hits += 1

    header_text = " ".join(
        c.get_text(" ", strip=True) for r in rows[:5] for c in r.find_all(["td", "th"])
    )
    year_hits = len(YEAR_RE.findall(header_text))
    date_hits = len(DATE_RE.findall(header_text))

    score = 0
    score += min(nrows // 5, 10)  # size helps
    score += min(ncols // 2, 10)
    score += min(first_col_hits, 10)
    score += min(year_hits + date_hits, 12)  # increased max points for year/date hits from 8 to 12

    meta = {
        "rows": nrows,
        "cols": ncols,
        "first_col_hits": first_col_hits,
        "header_year_hits": year_hits,
        "header_date_hits": date_hits,
    }
    return score, meta


def looks_like_statement_table(tbl, row_keywords) -> bool:
    """Heuristic acceptance test for a real financial statement table."""
    rows = tbl.find_all("tr")
    if len(rows) < 3:  # reduced minimum rows from 5 to 3 to be more inclusive
        return False

    first_col_hits = 0
    for r in rows[: min(30, len(rows))]:
        cells = r.find_all(["td", "th"])
        if not cells:
            continue
        left = cells[0].get_text(" ", strip=True).lower()
        if any(k in left for k in row_keywords):
            first_col_hits += 1

    # Require at least 5 keyword matches to pass
    if first_col_hits < 5:
        return False

    header_text = " ".join(
        c.get_text(" ", strip=True) for r in rows[:5] for c in r.find_all(["td", "th"])
    )
    year_hits = len(YEAR_RE.findall(header_text))
    date_hits = len(DATE_RE.findall(header_text))

    s, meta = score_table(tbl, row_keywords=row_keywords)
    has_ix = ix_count(tbl) >= 3  # strong signal

    # Accept if we see inline XBRL, or we have year/date headers (even with fewer statement rows), or high score
    return has_ix or (year_hits + date_hits) >= 2 or (
            meta["first_col_hits"] >= 5 and (year_hits + date_hits) >= 1) or s >= 8


def first_statement_table_after(node, row_keywords, min_rows=3, min_cols=3):  # reduced min_rows from 5 to 3
    """From a heading node, walk forward to the first table that 'looks like' a statement."""
    cur = node
    steps = 0
    while cur and steps < 3000:
        cur = cur.find_next()
        steps += 1
        if cur is None:
            break
        if getattr(cur, "name", None) == "table":
            rows = cur.find_all("tr")
            if len(rows) >= min_rows:
                cols = max((len(r.find_all(["td", "th"])) for r in rows), default=0)
                if cols >= min_cols and looks_like_statement_table(cur, row_keywords):
                    return cur
    return None


# ----------------------------
# Anchors / Headings
# ----------------------------
def find_anchor(soup: BeautifulSoup, title_list):
    # 1) Try TOC anchors first, resolving the href target to an actual id/name.
    for a in soup.find_all("a", href=True):
        if not a["href"].startswith("#"):
            continue
        txt = a.get_text(" ", strip=True).lower()
        if any(t in txt for t in title_list):
            target = a["href"][1:]
            tag = soup.find(id=target) or soup.find(attrs={"name": target})
            if tag:
                return tag

    # 2) Fallback to scanning headings/blocks, but skip rows inside the index table.
    for tag in soup.find_all(["h1", "h2", "h3", "h4", "div", "p", "span", "caption", "b", "strong", "a"]):
        txt = tag.get_text(" ", strip=True).lower()
        if any(t in txt for t in title_list):
            if in_toc_table(tag):
                continue
            return tag
    return None


def find_income_anchor(soup: BeautifulSoup):
    return find_anchor(soup, INCOME_TITLES)


def find_balance_anchor(soup: BeautifulSoup):
    return find_anchor(soup, BALANCE_TITLES)


def find_cashflow_anchor(soup: BeautifulSoup):
    return find_anchor(soup, CASHFLOW_TITLES)


# ----------------------------
# Year & ticker helpers (for filenames)
# ----------------------------
def extract_years_from_table(tbl) -> list[int]:
    years = []
    for tr in tbl.find_all("tr"):
        row_text = " ".join(td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"]))
        for y in re.findall(r"\b(?:19|20)\d{2}\b", row_text):
            try:
                years.append(int(y))
            except ValueError:
                continue
    return years


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def guess_ticker_from_doc(soup: BeautifulSoup, url: str) -> str:
    # 1) Look for dei:TradingSymbol facts
    symbols = []
    for ix in soup.find_all(lambda x: getattr(x, "name", "") and x.name.lower().endswith("nonfraction")):
        if ix.get("name", "").lower().endswith("tradingsymbol"):
            val = "".join(ix.stripped_strings)
            if 1 <= len(val) <= 6:
                symbols.append(val.upper())
    if symbols:
        # Prefer alphabetic-only symbols (e.g., MSFT, AAPL) over those with dots (BRK.B)
        symbols_sorted = sorted(symbols, key=lambda x: (("." in x), len(x)))
        return slug(symbols_sorted[0])

    # 2) Derive from filename in URL like ".../msft-20250630.htm"
    fname = urlparse(url).path.split("/")[-1].lower()
    m = re.match(r"([a-z]{1,6})-\d{8}\.htm", fname)
    if m:
        return slug(m.group(1))

    # 3) Use registrant name as last resort
    for ix in soup.find_all(lambda x: getattr(x, "name", "") and x.name.lower().endswith("nonfraction")):
        if ix.get("name", "").lower().endswith("entityregistrantname"):
            nm = "".join(ix.stripped_strings)
            return slug(nm)[:6] or "company"

    return "company"


def build_base_stub(soup: BeautifulSoup, url: str, prefer_tbl=None) -> str:
    ticker = guess_ticker_from_doc(soup, url) or "company"
    year = None
    if prefer_tbl is not None:
        ys = extract_years_from_table(prefer_tbl)
        if ys:
            year = max(ys)
    if year is None:
        # Scan whole document if needed
        ys = extract_years_from_table(soup)
        year = max(ys) if ys else ""
    return f"{ticker}_{year}" if year else ticker


# ----------------------------
# Locators
# ----------------------------
def locate_income_table(url: str):
    """Backward-compatible entry that locates the income statement (fetches once)."""
    soup = fetch_soup(url)
    print("Fetched single HTML document (SEC ignores #fragment for server response).")
    anchor = find_income_anchor(soup)
    if anchor:
        anchor_txt = anchor.get_text(" ", strip=True)
        print(f"Found income statement anchor/heading: {anchor_txt[:120]}...")
        tbl = first_statement_table_after(anchor, ROW_KEYWORDS)
        if tbl:
            cap = nearby_caption(tbl)
            print("Picked first valid statement table after heading.")
            return soup, tbl, cap
        else:
            print("No valid statement table found after heading; falling back to global scoring.")
    else:
        print("No explicit income heading found; falling back to global scoring.")

    # Fallback: score all tables
    candidates = []
    for i, t in enumerate(soup.find_all("table")):
        s, meta = score_table(t, row_keywords=ROW_KEYWORDS)
        if looks_like_statement_table(t, ROW_KEYWORDS):
            s += 5  # small boost if it passes the look test
        candidates.append((s, i, meta, t))
    candidates.sort(reverse=True, key=lambda x: x[0])
    if candidates:
        best_tbl = candidates[0][3]
        cap = nearby_caption(best_tbl)
        print("Selected best-scoring income table from fallback.")
        return soup, best_tbl, cap
    raise RuntimeError("No tables found in filing.")


def locate_statement_from_soup(soup: BeautifulSoup, title_list, row_keywords, label: str):
    anchor = find_anchor(soup, title_list)
    if anchor:
        anchor_txt = anchor.get_text(" ", strip=True)
        print(f"Found {label} anchor/heading: {anchor_txt[:120]}...")
        tbl = first_statement_table_after(anchor, row_keywords)
        if tbl:
            cap = nearby_caption(tbl)
            print(f"Picked first valid {label} table after heading.")
            return tbl, cap
        else:
            print(f"No valid table found directly after {label} heading; falling back to global scoring.")
    else:
        print(f"No explicit {label} heading found; falling back to global scoring.")

    candidates = []
    for i, t in enumerate(soup.find_all("table")):
        s, meta = score_table(t, row_keywords=row_keywords)
        if looks_like_statement_table(t, row_keywords):
            s += 5
        candidates.append((s, i, meta, t))
    candidates.sort(reverse=True, key=lambda x: x[0])
    if candidates:
        best_tbl = candidates[0][3]
        cap = nearby_caption(best_tbl)
        print(f"Selected best-scoring {label} table from fallback.")
        return best_tbl, cap
    raise RuntimeError(f"No {label} tables found in filing.")


# ----------------------------
# Output
# ----------------------------
def save_table_html(tbl, path="found_income_table.html"):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)  # ensure folder exists

    html = str(tbl)
    with open(p, "w", encoding="utf-8") as f:
        f.write("<!doctype html><meta charset='utf-8'>\n")
        f.write("""<style>
:root {
    --accent: #64b5f6;
    --border: #444;
}
table {
    border-collapse: collapse;
    width: 100%;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
    border: 1px solid var(--border) !important;
}
td, th {
    border: 1px solid var(--border) !important;
    padding: 8px 12px;
    font-size: 12px;
    color: white !important;
    text-align: left;
}
tr {
    background-color: #121821 !important;
}
/* Force td[colspan] elements to inherit tr background and use white color */
td[colspan] {
    background-color: #121821 !important;
    color: white !important;
}
/* Override any inline styles on td elements with colspan */
td[colspan][style] {
    background-color: #121821 !important;
    color: white !important;
}
/* Override specific inline color styles */
td[style*="color:#000000"], td[style*="color: #000000"], td[style*="color:black"], td[style*="color: black"] {
    color: white !important;
    background-color: #121821 !important;
}
/* Override any inline styles */
td[style*="color"], th[style*="color"] {
    color: white !important;
    background-color: #121821 !important;
}
/* Only apply white color to table elements, not globally */
table * {
    color: white !important;
    border-color: var(--border) !important;
}
/* Additional border overrides for table elements only */
table *, table *:before, table *:after {
    border-color: var(--border) !important;
}
</style>
""")
        f.write(html)
    print(f"Saved table snippet to {p}")


def table_to_dataframe(tbl) -> pd.DataFrame:
    """Convert a BeautifulSoup table to a pandas DataFrame"""
    rows = tbl.find_all("tr")
    if not rows:
        return pd.DataFrame()

    data = []
    for row in rows:
        cells = row.find_all(["td", "th"])
        row_data = []
        for cell in cells:
            # Get text and strip whitespace
            text = cell.get_text(" ", strip=True)
            row_data.append(text)
        if row_data:
            data.append(row_data)

    if not data:
        return pd.DataFrame()

    # Create DataFrame
    df = pd.DataFrame(data)

    max_passes = 10
    for _ in range(max_passes):
        changes_made = False
        for row_idx in range(len(df)):
            for col_idx in range(len(df.columns) - 1):
                cell_value = str(df.iloc[row_idx, col_idx]).strip()
                next_value = str(df.iloc[row_idx, col_idx + 1]).strip()

                if cell_value == '$' and next_value and next_value not in ['', 'nan', 'NaN', 'None']:
                    df.iloc[row_idx, col_idx] = next_value
                    for shift_col in range(col_idx + 1, len(df.columns) - 1):
                        df.iloc[row_idx, shift_col] = df.iloc[row_idx, shift_col + 1]
                    df.iloc[row_idx, len(df.columns) - 1] = ''
                    changes_made = True

        if not changes_made:
            break

    columns_to_keep = []
    for col in df.columns:
        col_values = df[col].astype(str).str.strip()
        meaningful_values = col_values[~col_values.isin(['', 'nan', 'NaN', 'None'])]
        if len(meaningful_values) > 0:
            columns_to_keep.append(col)

    if columns_to_keep:
        df = df[columns_to_keep]

    df.columns = range(len(df.columns))

    header_rows = set()
    for row_idx in range(min(5, len(df))):
        row_text = ' '.join(str(df.iloc[row_idx, col]) for col in df.columns)

        if (re.search(r'\b(?:19|20)\d{2}\b', row_text) or
                re.search(
                    r'(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}',
                    row_text, re.IGNORECASE) or
                re.search(r'Year\s+Ended|Years\s+Ended|Period\s+Ended', row_text, re.IGNORECASE)):
            header_rows.add(row_idx)

    if len(df.columns) >= 5:  # Make sure we have at least 5 columns (0-4)
        for row_idx in range(len(df)):
            value_in_col_e = str(df.iloc[row_idx, 4]).strip()
            # If there's a non-empty value in column E, move it to column D
            if value_in_col_e and value_in_col_e not in ['', 'nan', 'NaN', 'None']:
                df.iloc[row_idx, 3] = value_in_col_e
                df.iloc[row_idx, 4] = ''

    for row_idx in range(len(df)):
        if row_idx in header_rows:
            continue

        row_values = [str(df.iloc[row_idx, col]).strip() for col in range(len(df.columns))]
        cleaned_row = []

        for val in row_values:
            if val not in ['', 'nan', 'NaN', 'None']:
                cleaned_row.append(val)

        while len(cleaned_row) < len(df.columns):
            cleaned_row.append('')

        for col_idx in range(len(df.columns)):
            df.iloc[row_idx, col_idx] = cleaned_row[col_idx]

    return df


def save_table_excel(tbl, path="found_income_table.xlsx"):
    """Save a table as Excel file"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)

    df = table_to_dataframe(tbl)
    df.to_excel(p, index=False, header=False)
    print(f"Saved Excel: {p}")


def create_multi_year_excel(statements_by_year: dict, ticker: str) -> BytesIO:
    """
    Create an Excel workbook with one sheet per statement-year combination.

    Args:
        statements_by_year: Dict mapping year -> {'balance': table, 'income': table, 'cashflow': table}
        ticker: Stock ticker symbol

    Returns:
        BytesIO buffer containing the Excel workbook
    """
    output = BytesIO()

    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        # Sort years in descending order (most recent first)
        years = sorted(statements_by_year.keys(), reverse=True)

        for year in years:
            year_data = statements_by_year[year]

            # Balance Sheet
            if year_data.get('balance'):
                balance_df = table_to_dataframe(year_data['balance'])
                if not balance_df.empty:
                    sheet_name = f"BS {year}"
                    # Write title
                    title_df = pd.DataFrame([['Balance Sheet']])
                    title_df.to_excel(writer, sheet_name=sheet_name, startrow=0,
                                      index=False, header=False)
                    # Write balance sheet data
                    balance_df.to_excel(writer, sheet_name=sheet_name, startrow=1,
                                        index=False, header=False)

                    # Auto-adjust column widths
                    try:
                        worksheet = writer.sheets[sheet_name]
                        for column in worksheet.columns:
                            max_length = 0
                            column_letter = column[0].column_letter
                            for cell in column:
                                try:
                                    if cell.value:
                                        max_length = max(max_length, len(str(cell.value)))
                                except:
                                    pass
                            adjusted_width = min(max_length + 2, 50)
                            worksheet.column_dimensions[column_letter].width = adjusted_width
                    except Exception as e:
                        print(f"Warning: Could not auto-adjust columns for BS {year}: {e}")

            # Income Statement
            if year_data.get('income'):
                income_df = table_to_dataframe(year_data['income'])
                if not income_df.empty:
                    sheet_name = f"IS {year}"
                    # Write title
                    title_df = pd.DataFrame([['Income Statement']])
                    title_df.to_excel(writer, sheet_name=sheet_name, startrow=0,
                                      index=False, header=False)
                    # Write income statement data
                    income_df.to_excel(writer, sheet_name=sheet_name, startrow=1,
                                       index=False, header=False)

                    # Auto-adjust column widths
                    try:
                        worksheet = writer.sheets[sheet_name]
                        for column in worksheet.columns:
                            max_length = 0
                            column_letter = column[0].column_letter
                            for cell in column:
                                try:
                                    if cell.value:
                                        max_length = max(max_length, len(str(cell.value)))
                                except:
                                    pass
                            adjusted_width = min(max_length + 2, 50)
                            worksheet.column_dimensions[column_letter].width = adjusted_width
                    except Exception as e:
                        print(f"Warning: Could not auto-adjust columns for IS {year}: {e}")

            # Cash Flow Statement
            if year_data.get('cashflow'):
                cashflow_df = table_to_dataframe(year_data['cashflow'])
                if not cashflow_df.empty:
                    sheet_name = f"CF {year}"
                    # Write title
                    title_df = pd.DataFrame([['Cash Flow Statement']])
                    title_df.to_excel(writer, sheet_name=sheet_name, startrow=0,
                                      index=False, header=False)
                    # Write cash flow statement data
                    cashflow_df.to_excel(writer, sheet_name=sheet_name, startrow=1,
                                         index=False, header=False)

                    # Auto-adjust column widths
                    try:
                        worksheet = writer.sheets[sheet_name]
                        for column in worksheet.columns:
                            max_length = 0
                            column_letter = column[0].column_letter
                            for cell in column:
                                try:
                                    if cell.value:
                                        max_length = max(max_length, len(str(cell.value)))
                                except:
                                    pass
                            adjusted_width = min(max_length + 2, 50)
                            worksheet.column_dimensions[column_letter].width = adjusted_width
                    except Exception as e:
                        print(f"Warning: Could not auto-adjust columns for CF {year}: {e}")

    output.seek(0)
    return output


# ----------------------------
# Main
# ----------------------------
if __name__ == "__main__":
    url = input("Enter SEC filing URL: ").strip()

    # Fetch once, reuse for all three statements
    soup = fetch_soup(url)
    print("Fetched single HTML document (SEC ignores #fragment for server response).")

    # Income
    income_tbl = None
    try:
        income_tbl, income_cap = locate_statement_from_soup(
            soup, INCOME_TITLES, ROW_KEYWORDS, "Income Statement"
        )
        print("Nearby caption/heading preview (Income):",
              income_cap[:160].replace("\n", " "), "...")
    except Exception as e:
        print("Income statement not found:", e)

    # Balance Sheet
    balance_tbl = None
    try:
        balance_tbl, balance_cap = locate_statement_from_soup(
            soup, BALANCE_TITLES, BALANCE_ROW_KEYWORDS, "Balance Sheet"
        )
        print("Nearby caption/heading preview (Balance):",
              balance_cap[:160].replace("\n", " "), "...")
    except Exception as e:
        print("Balance sheet not found:", e)

    # Cash Flow Statement
    cash_tbl = None
    try:
        cash_tbl, cash_cap = locate_statement_from_soup(
            soup, CASHFLOW_TITLES, CASHFLOW_ROW_KEYWORDS, "Cash Flow Statement"
        )
        print("Nearby caption/heading preview (Cash Flow):",
              cash_cap[:160].replace("\n", " "), "...")
    except Exception as e:
        print("Cash flow statement not found:", e)

    # Build base stub (ticker + latest year), prefer income table for year detection
    base_stub = build_base_stub(soup, url, prefer_tbl=income_tbl)

    # Create output directory named after base_stub (e.g., wmt_2024/)
    out_dir = Path(base_stub)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Save Income
    if income_tbl is not None:
        save_table_html(income_tbl, out_dir / f"{base_stub}_income_statement.html")
        save_table_excel(income_tbl, out_dir / f"{base_stub}_income_statement.xlsx")

    # Save Balance Sheet
    if balance_tbl is not None:
        save_table_html(balance_tbl, out_dir / f"{base_stub}_balance_sheet.html")
        save_table_excel(balance_tbl, out_dir / f"{base_stub}_balance_sheet.xlsx")

    # Save Cash Flow Statement
    if cash_tbl is not None:
        save_table_html(cash_tbl, out_dir / f"{base_stub}_cash_flow_statement.html")
        save_table_excel(cash_tbl, out_dir / f"{base_stub}_cash_flow_statement.xlsx")

    print(f"All done. Outputs saved in folder: {out_dir.resolve()}")
