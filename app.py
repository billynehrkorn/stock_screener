"""
Stock Screener Web App

A Flask-based stock screener with dark, modern UI.

Run Instructions:
1) pip install -r requirements.txt
2) python app.py
3) Visit http://localhost:5001/

Features:
- Search stocks by ticker or company name
- View price charts (1 year daily data)
- Display key financial metrics
- Dark theme with responsive design
- Export financials to Excel
"""

from flask import Flask, render_template, request, jsonify, send_from_directory, send_file
import yfinance as yf
import pandas as pd
import os
from datetime import datetime, timedelta
import time
import re
import requests
import json
from pathlib import Path
import locator

app = Flask(__name__)

# In-memory cache with TTL
cache = {}
CACHE_TTL = 300  # 5 minutes
FINANCIALS_CACHE_TTL = 86400  # 24 hours

# Global stock data
stock_data = []

sec_ticker_to_cik = {}

def load_stock_data():
    """Load stock tickers from CSV files"""
    global stock_data
    stock_data = []

    csv_files = ['data/stock_tickers_nyse.csv', 'data/stock_tickers_nasdaq.csv']

    for file_path in csv_files:
        if os.path.exists(file_path):
            try:
                # Read CSV with robust handling
                df = pd.read_csv(file_path, header=None, names=['ticker', 'name'], dtype=str)

                # Strip whitespace
                df['ticker'] = df['ticker'].str.strip()
                df['name'] = df['name'].str.strip()

                # Drop rows with null/empty tickers
                df = df.dropna(subset=['ticker'])
                df = df[df['ticker'] != '']

                # Check if first row is header and remove if so
                if len(df) > 0 and (df.iloc[0]['ticker'].lower() == 'ticker' or df.iloc[0]['ticker'].lower() == 'symbol'):
                    df = df.iloc[1:]

                # Add to stock data
                for _, row in df.iterrows():
                    if pd.notna(row['ticker']) and row['ticker'].strip():
                        stock_data.append({
                            'ticker': row['ticker'].upper(),
                            'name': row['name'] if pd.notna(row['name']) else row['ticker']
                        })
            except Exception as e:
                print(f"Error loading {file_path}: {e}")

def load_sec_ticker_mapping():
    """Load SEC ticker to CIK mapping from SEC API"""
    global sec_ticker_to_cik

    cache_key = "sec_ticker_mapping"
    cached = get_cached_data(cache_key)
    if cached:
        sec_ticker_to_cik = cached
        return

    try:
        print("Loading SEC ticker to CIK mapping...")
        response = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers=locator.HEADERS,
            timeout=30
        )
        response.raise_for_status()
        time.sleep(locator.SEC_SLEEP_S)

        data = response.json()
        mapping = {}

        for entry in data.values():
            ticker = entry.get('ticker', '').upper()
            cik = entry.get('cik_str')
            if ticker and cik:
                # Pad CIK to 10 digits
                padded_cik = str(cik).zfill(10)
                mapping[ticker] = {
                    'cik': padded_cik,
                    'cik_no_leading_zeros': str(cik)
                }

        sec_ticker_to_cik = mapping
        set_cached_data(cache_key, mapping)
        print(f"Loaded {len(mapping)} SEC ticker mappings")

    except Exception as e:
        print(f"Error loading SEC ticker mapping: {e}")
        sec_ticker_to_cik = {}

def get_sec_filings(ticker):
    """Get last 5 years of 10-K filings for a ticker"""
    if ticker not in sec_ticker_to_cik:
        return []

    cik_info = sec_ticker_to_cik[ticker]
    cik = cik_info['cik']
    cik_no_zeros = cik_info['cik_no_leading_zeros']

    try:
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        response = requests.get(url, headers=locator.HEADERS, timeout=30)
        response.raise_for_status()
        time.sleep(locator.SEC_SLEEP_S)

        data = response.json()
        filings = data.get('filings', {}).get('recent', {})

        # Find 10-K filings
        forms = filings.get('form', [])
        accession_numbers = filings.get('accessionNumber', [])
        primary_documents = filings.get('primaryDocument', [])
        filing_dates = filings.get('filingDate', [])

        ten_k_filings = []
        current_year = datetime.now().year
        target_years = list(range(current_year - 4, current_year + 1))  # Last 5 years

        for i, form in enumerate(forms):
            if form == '10-K' and i < len(accession_numbers) and i < len(primary_documents):
                filing_date = filing_dates[i] if i < len(filing_dates) else ''
                try:
                    filing_year = int(filing_date[:4]) if filing_date else 0
                    if filing_year in target_years:
                        accession = accession_numbers[i].replace('-', '')
                        primary_doc = primary_documents[i]

                        filing_url = f"https://www.sec.gov/Archives/edgar/data/{cik_no_zeros}/{accession}/{primary_doc}"

                        ten_k_filings.append({
                            'year': filing_year,
                            'url': filing_url,
                            'filing_date': filing_date,
                            'accession': accession_numbers[i]
                        })
                except ValueError:
                    continue

        # Sort by year descending and take most recent for each year
        ten_k_filings.sort(key=lambda x: x['year'], reverse=True)

        # Keep only one filing per year (most recent)
        seen_years = set()
        unique_filings = []
        for filing in ten_k_filings:
            if filing['year'] not in seen_years:
                unique_filings.append(filing)
                seen_years.add(filing['year'])

        return unique_filings[:5]  # Last 5 years max

    except Exception as e:
        print(f"Error getting SEC filings for {ticker}: {e}")
        return []

def extract_and_save_statements(ticker, filing_url, year):
    """Extract financial statements from a SEC filing and save as HTML"""
    try:
        print(f"Processing {ticker} {year} filing...")

        # Create export directory
        export_dir = Path(f"exports/financials/{ticker}/{year}")
        export_dir.mkdir(parents=True, exist_ok=True)

        # Fetch the filing once
        soup = locator.fetch_soup(filing_url)

        statements = {}

        # Extract Income Statement
        try:
            income_tbl, income_cap = locator.locate_statement_from_soup(
                soup, locator.INCOME_TITLES, locator.ROW_KEYWORDS, "Income Statement"
            )
            income_path = export_dir / "income.html"
            locator.save_table_html(income_tbl, income_path)
            statements['income'] = f"/financials/{ticker}/{year}/income.html"
            print(f"Saved income statement for {ticker} {year}")
        except Exception as e:
            print(f"Could not extract income statement for {ticker} {year}: {e}")
            statements['income'] = None

        # Extract Balance Sheet
        try:
            balance_tbl, balance_cap = locator.locate_statement_from_soup(
                soup, locator.BALANCE_TITLES, locator.BALANCE_ROW_KEYWORDS, "Balance Sheet"
            )
            balance_path = export_dir / "balance.html"
            locator.save_table_html(balance_tbl, balance_path)
            statements['balance'] = f"/financials/{ticker}/{year}/balance.html"
            print(f"Saved balance sheet for {ticker} {year}")
        except Exception as e:
            print(f"Could not extract balance sheet for {ticker} {year}: {e}")
            statements['balance'] = None

        # Extract Cash Flow Statement
        try:
            cashflow_tbl, cashflow_cap = locator.locate_statement_from_soup(
                soup, locator.CASHFLOW_TITLES, locator.CASHFLOW_ROW_KEYWORDS, "Cash Flow Statement"
            )
            cashflow_path = export_dir / "cashflow.html"
            locator.save_table_html(cashflow_tbl, cashflow_path)
            statements['cashflow'] = f"/financials/{ticker}/{year}/cashflow.html"
            print(f"Saved cash flow statement for {ticker} {year}")
        except Exception as e:
            print(f"Could not extract cash flow statement for {ticker} {year}: {e}")
            statements['cashflow'] = None

        return statements

    except Exception as e:
        print(f"Error processing {ticker} {year} filing: {e}")
        return {'income': None, 'balance': None, 'cashflow': None, 'error': str(e)}

def fmt_int(n):
    """Format integer with commas"""
    if n is None or pd.isna(n):
        return "—"
    try:
        return f"{int(n):,}"
    except:
        return "—"

def fmt_large(n):
    """Format large numbers with K/M/B/T suffixes"""
    if n is None or pd.isna(n):
        return "—"
    try:
        n = float(n)
        if abs(n) >= 1e12:
            return f"{n/1e12:.2f}T"
        elif abs(n) >= 1e9:
            return f"{n/1e9:.2f}B"
        elif abs(n) >= 1e6:
            return f"{n/1e6:.2f}M"
        elif abs(n) >= 1e3:
            return f"{n/1e3:.2f}K"
        else:
            return f"{n:,.0f}"
    except:
        return "—"

def fmt_price(n):
    """Format price with 2 decimals and commas"""
    if n is None or pd.isna(n):
        return "—"
    try:
        return f"{float(n):,.2f}"
    except:
        return "—"

def fmt_ratio(n):
    """Format ratio with 2 decimals"""
    if n is None or pd.isna(n):
        return "—"
    try:
        return f"{float(n):.2f}"
    except:
        return "—"

def fmt_pct(n):
    """Format ratio as percentage with 2 decimals"""
    if n is None or pd.isna(n):
        return "—"
    try:
        return f"{float(n)*100:.2f}%"
    except:
        return "—"

def fmt_date(epoch_or_ts):
    """Format epoch timestamp or date to MMM DD, YYYY"""
    if epoch_or_ts is None or pd.isna(epoch_or_ts):
        return "—"
    try:
        if isinstance(epoch_or_ts, (int, float)):
            dt = datetime.fromtimestamp(epoch_or_ts)
        else:
            dt = pd.to_datetime(epoch_or_ts)
        return dt.strftime("%b %d, %Y")
    except:
        return "—"

def get_quote_stats(ticker):
    """Get comprehensive quote statistics with robust fallbacks"""
    cache_key = f"quote_stats_{ticker}"
    cached = get_cached_data(cache_key)
    if cached:
        return cached

    try:
        stock = yf.Ticker(ticker)

        # Get data sources with fallbacks
        try:
            fast_info = stock.fast_info
        except:
            fast_info = {}

        try:
            info = stock.info
        except:
            info = {}

        # Get history for fallbacks
        try:
            hist_5d = stock.history(period="5d")
            hist_1d = stock.history(period="1d", interval="1m")
        except:
            hist_5d = pd.DataFrame()
            hist_1d = pd.DataFrame()

        stats = {}

        # Previous Close
        prev_close = fast_info.get("previous_close") or info.get("previousClose")
        if not prev_close and not hist_5d.empty and len(hist_5d) >= 2:
            prev_close = hist_5d["Close"].iloc[-2]
        stats["Previous Close"] = fmt_price(prev_close)

        # Open
        open_price = fast_info.get("open") or info.get("open")
        stats["Open"] = fmt_price(open_price)

        # Bid
        bid = fast_info.get("bid") or info.get("bid")
        bid_size = fast_info.get("bid_size") or info.get("bidSize")
        if bid and bid_size:
            stats["Bid"] = f"{fmt_price(bid)} x {fmt_int(bid_size)}"
        elif bid:
            stats["Bid"] = fmt_price(bid)
        else:
            stats["Bid"] = "—"

        # Ask
        ask = fast_info.get("ask") or info.get("ask")
        ask_size = fast_info.get("ask_size") or info.get("askSize")
        if ask and ask_size:
            stats["Ask"] = f"{fmt_price(ask)} x {fmt_int(ask_size)}"
        elif ask:
            stats["Ask"] = fmt_price(ask)
        else:
            stats["Ask"] = "—"

        # Day's Range
        day_low = fast_info.get("day_low") or info.get("dayLow")
        day_high = fast_info.get("day_high") or info.get("dayHigh")
        if day_low and day_high:
            stats["Day's Range"] = f"{fmt_price(day_low)} - {fmt_price(day_high)}"
        else:
            stats["Day's Range"] = "—"

        # 52 Week Range
        year_low = fast_info.get("year_low") or info.get("fiftyTwoWeekLow")
        year_high = fast_info.get("year_high") or info.get("fiftyTwoWeekHigh")
        if year_low and year_high:
            stats["52 Week Range"] = f"{fmt_price(year_low)} - {fmt_price(year_high)}"
        else:
            stats["52 Week Range"] = "—"

        # Volume
        volume = fast_info.get("last_volume")
        if not volume and not hist_1d.empty:
            volume = hist_1d["Volume"].iloc[-1]
        elif not volume and not hist_5d.empty:
            volume = hist_5d["Volume"].iloc[-1]
        stats["Volume"] = fmt_int(volume) if volume and volume > 1e6 else fmt_large(volume)

        # Avg. Volume
        avg_vol = (info.get("averageVolume") or
                  info.get("averageDailyVolume3Month") or
                  info.get("threeMonthAverageVolume"))
        stats["Avg. Volume"] = fmt_int(avg_vol) if avg_vol and avg_vol > 1e6 else fmt_large(avg_vol)

        # Market Cap (intraday)
        market_cap = fast_info.get("market_cap") or info.get("marketCap")
        stats["Market Cap (intraday)"] = fmt_large(market_cap)

        # Beta (5Y Monthly)
        beta = info.get("beta") or info.get("beta3Year")
        stats["Beta (5Y Monthly)"] = fmt_ratio(beta)

        # PE Ratio (TTM)
        pe = info.get("trailingPE") or fast_info.get("pe_ttm")
        if not pe:
            last_price = fast_info.get("last_price") or info.get("currentPrice")
            trailing_eps = info.get("trailingEps")
            if last_price and trailing_eps and trailing_eps != 0:
                pe = last_price / trailing_eps
        stats["PE Ratio (TTM)"] = fmt_ratio(pe)

        # EPS (TTM)
        eps = info.get("trailingEps")
        stats["EPS (TTM)"] = fmt_ratio(eps)

        # Earnings Date
        earnings_date = "—"
        if info.get("earningsTimestamp"):
            earnings_date = fmt_date(info.get("earningsTimestamp"))
        elif info.get("earningsTimestampStart") and info.get("earningsTimestampEnd"):
            start_date = fmt_date(info.get("earningsTimestampStart"))
            end_date = fmt_date(info.get("earningsTimestampEnd"))
            if start_date != "—" and end_date != "—":
                earnings_date = f"{start_date} - {end_date}"
        else:
            try:
                calendar = stock.calendar
                if not calendar.empty and 'Earnings Date' in calendar.columns:
                    earnings_date = fmt_date(calendar['Earnings Date'].iloc[0])
            except:
                pass
        stats["Earnings Date"] = earnings_date

        # Forward Dividend & Yield
        div_rate = info.get("dividendRate")
        div_yield = info.get("dividendYield")
        if div_rate and div_yield:
            stats["Forward Dividend & Yield"] = f"{fmt_price(div_rate)} ({fmt_pct(div_yield)})"
        elif div_rate:
            stats["Forward Dividend & Yield"] = f"{fmt_price(div_rate)} (—)"
        elif div_yield:
            stats["Forward Dividend & Yield"] = f"— ({fmt_pct(div_yield)})"
        else:
            stats["Forward Dividend & Yield"] = "—"

        # Ex-Dividend Date
        ex_div_date = info.get("exDividendDate")
        stats["Ex-Dividend Date"] = fmt_date(ex_div_date)

        # 1y Target Est
        target_price = info.get("targetMeanPrice") or info.get("targetMeanPriceRaw")
        stats["1y Target Est"] = fmt_price(target_price)

        # Cache for 2 minutes
        set_cached_data(cache_key, stats)
        return stats

    except Exception as e:
        print(f"Error getting quote stats for {ticker}: {e}")
        # Return default values for all fields
        return {
            "Previous Close": "—",
            "Open": "—",
            "Bid": "—",
            "Ask": "—",
            "Day's Range": "—",
            "52 Week Range": "—",
            "Volume": "—",
            "Avg. Volume": "—",
            "Market Cap (intraday)": "—",
            "Beta (5Y Monthly)": "—",
            "PE Ratio (TTM)": "—",
            "EPS (TTM)": "—",
            "Earnings Date": "—",
            "Forward Dividend & Yield": "—",
            "Ex-Dividend Date": "—",
            "1y Target Est": "—"
        }

def get_stock_stats(ticker):
    """Get stock statistics with caching"""
    cache_key = f"stats_{ticker}"
    cached = get_cached_data(cache_key)
    if cached:
        return cached

    try:
        stock = yf.Ticker(ticker)

        # Try fast_info first, fallback to info
        stats = {}

        try:
            fast_info = stock.fast_info
            info = stock.info
        except:
            fast_info = {}
            info = stock.info if hasattr(stock, 'info') else {}

        # Market Cap
        market_cap = fast_info.get('market_cap') if fast_info else None
        if not market_cap:
            market_cap = info.get('marketCap')
        stats['market_cap'] = fmt_large(market_cap)

        # Volume
        volume = fast_info.get('last_volume') if fast_info else None
        if not volume:
            try:
                hist = stock.history(period="5d", interval="1d")
                if not hist.empty:
                    volume = hist['Volume'].iloc[-1]
            except:
                volume = info.get('volume')
        stats['volume'] = fmt_int(volume) if volume and volume > 1e6 else fmt_large(volume)

        # Beta
        beta = info.get('beta') or info.get('beta3Year')
        stats['beta'] = f"{beta:.2f}" if beta and not pd.isna(beta) else "N/A"

        # 52-week range
        year_low = fast_info.get('year_low') if fast_info else info.get('fiftyTwoWeekLow')
        year_high = fast_info.get('year_high') if fast_info else info.get('fiftyTwoWeekHigh')
        current_price = fast_info.get('last_price') if fast_info else info.get('currentPrice')

        stats['year_low'] = year_low
        stats['year_high'] = year_high
        stats['current_price'] = current_price

        if year_low and year_high:
            stats['year_range'] = f"${year_low:.2f} - ${year_high:.2f}"
            if current_price:
                range_pct = ((current_price - year_low) / (year_high - year_low)) * 100
                stats['range_position'] = max(0, min(100, range_pct))
            else:
                stats['range_position'] = 50
        else:
            stats['year_range'] = "N/A"
            stats['range_position'] = 50

        # P/E Ratio
        pe = info.get('trailingPE') or info.get('forwardPE')
        stats['pe_ratio'] = f"{pe:.2f}" if pe and not pd.isna(pe) else "N/A"

        set_cached_data(cache_key, stats)
        return stats

    except Exception as e:
        print(f"Error getting stats for {ticker}: {e}")
        return {
            'market_cap': 'N/A',
            'volume': 'N/A',
            'beta': 'N/A',
            'year_range': 'N/A',
            'range_position': 50,
            'pe_ratio': 'N/A'
        }

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/screener/<ticker>')
def screener(ticker):
    ticker = ticker.upper().strip()

    # Validate ticker format
    if not re.match(r'^[A-Z.\-]{1,10}$', ticker):
        return render_template('screener.html', ticker=ticker, error="Invalid ticker format"), 400

    # Get stock stats
    stats = get_stock_stats(ticker)

    return render_template('screener.html', ticker=ticker, stats=stats)

@app.route('/api/price_data/<ticker>')
def price_data(ticker):
    ticker = ticker.upper().strip()

    range_param = request.args.get('range', '1Y').upper()

    valid_ranges = {'1D', '1W', '1M', '1Y', '5Y', 'ALL'}
    if range_param not in valid_ranges:
        return jsonify({'error': 'Invalid range parameter. Must be one of: 1D, 1W, 1M, 1Y, 5Y, ALL'}), 400

    cache_key = f"price_{ticker}_{range_param}"
    cached = get_cached_data(cache_key)
    if cached:
        return jsonify(cached)

    try:
        stock = yf.Ticker(ticker)

        range_mapping = {
            '1D': {'period': '1d', 'interval': '5m'},
            '1W': {'period': '7d', 'interval': '1d'},
            '1M': {'period': '1mo', 'interval': '1d'},
            '1Y': {'period': '1y', 'interval': '1d'},
            '5Y': {'period': '5y', 'interval': '1mo'},
            'ALL': {'period': 'max', 'interval': '1mo'}
        }

        params = range_mapping[range_param]
        hist = stock.history(period=params['period'], interval=params['interval'])

        if hist.empty:
            return jsonify({'error': 'No data found for ticker'}), 404

        dates = [date.strftime('%Y-%m-%d') for date in hist.index]
        closes = hist['Close'].tolist()

        first_price = closes[0] if closes else 0
        last_price = closes[-1] if closes else 0
        price_change = last_price - first_price
        price_change_pct = (price_change / first_price * 100) if first_price != 0 else 0

        data = {
            'dates': dates,
            'closes': closes,
            'price_change': price_change,
            'price_change_pct': price_change_pct,
            'current_price': last_price
        }
        set_cached_data(cache_key, data)

        return jsonify(data)

    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/financials/<ticker>')
def financials_api(ticker):
    ticker = ticker.upper().strip()

    # Validate ticker format
    if not re.match(r'^[A-Z.\-]{1,10}$', ticker):
        return jsonify({'error': 'Invalid ticker format'}), 400

    # Check for force refresh
    force = request.args.get('force') == '1'

    cache_key = f"financials_{ticker}"
    if not force:
        cached = get_cached_financials(cache_key)
        if cached:
            return jsonify(cached)

    try:
        # Get SEC filings
        filings = get_sec_filings(ticker)

        if not filings:
            return jsonify({
                'ticker': ticker,
                'error': 'No SEC filings found for this ticker',
                'years': [],
                'files': {}
            })

        years = []
        files = {}

        for filing in filings:
            year = str(filing['year'])
            years.append(year)

            try:
                statements = extract_and_save_statements(ticker, filing['url'], year)
                files[year] = statements
            except Exception as e:
                print(f"Error processing {ticker} {year}: {e}")
                files[year] = {
                    'income': None,
                    'balance': None,
                    'cashflow': None,
                    'error': str(e)
                }

        result = {
            'ticker': ticker,
            'years': years,
            'files': files
        }

        set_cached_financials(cache_key, result)
        return jsonify(result)

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/financials/<ticker>/<year>/<filename>')
def serve_financial_statement(ticker, year, filename):
    """Serve financial statement HTML files"""
    ticker = ticker.upper().strip()

    # Validate inputs
    if not re.match(r'^[A-Z.\-]{1,10}$', ticker):
        return "Invalid ticker", 400

    if not re.match(r'^\d{4}$', year):
        return "Invalid year", 400

    if filename not in ['income.html', 'balance.html', 'cashflow.html']:
        return "Invalid filename", 400

    try:
        directory = f"exports/financials/{ticker}/{year}"
        return send_from_directory(directory, filename)
    except FileNotFoundError:
        return "File not found", 404

@app.route('/search')
def search():
    query = request.args.get('q', '').strip().lower()

    if not query or len(query) < 1:
        return jsonify([])

    matches = []
    for stock in stock_data:
        if (query in stock['ticker'].lower() or
            query in stock['name'].lower()):
            matches.append(stock)
            if len(matches) >= 10:
                break

    return jsonify(matches)

@app.route('/healthz')
def health():
    return "ok"

@app.route('/api/quote_stats/<ticker>')
def quote_stats_api(ticker):
    ticker = ticker.upper().strip()

    # Validate ticker format
    if not re.match(r'^[A-Z.\-]{1,10}$', ticker):
        return jsonify({'error': 'Invalid ticker format'}), 400

    try:
        stats = get_quote_stats(ticker)
        return jsonify({
            'ticker': ticker,
            'stats': stats
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/export_excel/<ticker>')
def export_excel(ticker):
    ticker = ticker.upper().strip()

    # Validate ticker format
    if not re.match(r'^[A-Z.\-]{1,10}$', ticker):
        return jsonify({'error': 'Invalid ticker format'}), 400

    try:
        # Get SEC filings
        filings = get_sec_filings(ticker)

        if not filings:
            return jsonify({'error': 'No SEC filings found for this ticker'}), 404

        statements_by_year = {}

        for filing in filings:
            year = filing['year']

            try:
                # Fetch the filing once
                soup = locator.fetch_soup(filing['url'])

                year_statements = {}

                # Extract Balance Sheet
                try:
                    balance_tbl, _ = locator.locate_statement_from_soup(
                        soup, locator.BALANCE_TITLES, locator.BALANCE_ROW_KEYWORDS, "Balance Sheet"
                    )
                    year_statements['balance'] = balance_tbl
                    print(f"Extracted balance sheet for {ticker} {year}")
                except Exception as e:
                    print(f"Could not extract balance sheet for {ticker} {year}: {e}")
                    year_statements['balance'] = None

                # Extract Income Statement
                try:
                    income_tbl, _ = locator.locate_statement_from_soup(
                        soup, locator.INCOME_TITLES, locator.ROW_KEYWORDS, "Income Statement"
                    )
                    year_statements['income'] = income_tbl
                    print(f"Extracted income statement for {ticker} {year}")
                except Exception as e:
                    print(f"Could not extract income statement for {ticker} {year}: {e}")
                    year_statements['income'] = None

                # Extract Cash Flow Statement
                try:
                    cashflow_tbl, _ = locator.locate_statement_from_soup(
                        soup, locator.CASHFLOW_TITLES, locator.CASHFLOW_ROW_KEYWORDS, "Cash Flow Statement"
                    )
                    year_statements['cashflow'] = cashflow_tbl
                    print(f"Extracted cash flow statement for {ticker} {year}")
                except Exception as e:
                    print(f"Could not extract cash flow statement for {ticker} {year}: {e}")
                    year_statements['cashflow'] = None

                # Only add if we got at least one statement
                if any(year_statements.values()):
                    statements_by_year[year] = year_statements

            except Exception as e:
                print(f"Error processing {ticker} {year}: {e}")
                continue

        if not statements_by_year:
            return jsonify({'error': 'Could not extract any financial statements'}), 500

        # Create Excel file
        excel_buffer = locator.create_multi_year_excel(statements_by_year, ticker)

        # Send the file
        return send_file(
            excel_buffer,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=f'{ticker}_financials.xlsx'
        )

    except Exception as e:
        print(f"Error exporting Excel for {ticker}: {e}")
        return jsonify({'error': str(e)}), 500

def get_cached_data(key):
    """Get data from cache if not expired"""
    if key in cache:
        data, timestamp = cache[key]
        if time.time() - timestamp < CACHE_TTL:
            return data
    return None

def set_cached_data(key, data):
    """Set data in cache with timestamp"""
    cache[key] = (data, time.time())

def get_cached_financials(key):
    """Get financials data from cache if not expired (24h TTL)"""
    if key in cache:
        data, timestamp = cache[key]
        if time.time() - timestamp < FINANCIALS_CACHE_TTL:
            return data
    return None

def set_cached_financials(key, data):
    """Set financials data in cache with timestamp"""
    cache[key] = (data, time.time())

if __name__ == '__main__':
    # Load stock data on startup
    load_stock_data()
    print(f"Loaded {len(stock_data)} stocks")

    load_sec_ticker_mapping()

    app.run(debug=True, host="0.0.0.0", port=5001)
