"""
관심종목 기술적 신호 및 drawdown 계산.
docs/data/watchlist.json → 각 종목 신호 계산 → docs/data/watchlist_signals.json
"""
import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import FinanceDataReader as fdr

logger = logging.getLogger(__name__)

WATCHLIST_PATH = Path("docs/data/watchlist.json")
OUTPUT_PATH = Path("docs/data/watchlist_signals.json")
SIGNALS_DIR = Path("docs/data/signals")
HISTORY_DAYS = 90


def _load_watchlist():
    if not WATCHLIST_PATH.exists():
        return {"kr": [], "us": []}
    with open(WATCHLIST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _get_market_map():
    try:
        kospi = fdr.StockListing("KOSPI")[["Code"]].copy()
        kospi["Market"] = "KOSPI"
        kosdaq = fdr.StockListing("KOSDAQ")[["Code"]].copy()
        kosdaq["Market"] = "KOSDAQ"
        df = pd.concat([kospi, kosdaq], ignore_index=True)
        df["Code"] = df["Code"].astype(str).str.zfill(6)
        return dict(zip(df["Code"], df["Market"]))
    except Exception as e:
        logger.warning(f"시장 정보 로딩 실패: {e}")
        return {}


def _fetch_kr_prices(code: str, start_date: str):
    try:
        df = fdr.DataReader(code, start=start_date)
        if df is None or df.empty:
            return None
        df.columns = df.columns.str.capitalize()
        if "Close" not in df.columns:
            return None
        s = df["Close"].dropna()
        s.index = pd.to_datetime(s.index).normalize()
        return s
    except Exception:
        return None


def _fetch_us_prices(ticker: str, start_date: str):
    try:
        import yfinance as yf
        t = yf.Ticker(ticker)
        hist = t.history(start=start_date, interval="1d")
        if hist.empty:
            return None
        s = hist["Close"].dropna()
        s.index = s.index.normalize()
        return s
    except Exception:
        return None


def _find_crossings(prices: pd.Series, peak: pd.Series, threshold: float) -> list:
    """새로운 하락 이벤트(임계값 아래로 처음 진입한 날짜) 목록 반환."""
    was_below = False
    crossings = []
    for date, is_below in (((peak - prices) / peak) >= threshold).items():
        if is_below and not was_below:
            crossings.append(date.strftime("%Y-%m-%d"))
        was_below = is_below
    return crossings


def _scan_kr_signal_history(code: str) -> dict:
    """최근 HISTORY_DAYS일치 신호 파일에서 종목 등장 이력 반환."""
    bw, bb80 = [], []
    cutoff = (datetime.now() - timedelta(days=HISTORY_DAYS)).strftime("%Y-%m-%d")

    if not SIGNALS_DIR.exists():
        return {"bw": [], "bb80": []}

    for json_file in sorted(SIGNALS_DIR.glob("????-??-??.json"), reverse=True):
        date_str = json_file.stem
        if date_str < cutoff:
            break
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if any(e.get("code") == code for e in data.get("A", [])):
                bw.append(date_str)
            if any(e.get("code") == code for e in data.get("B", [])):
                bb80.append(date_str)
        except Exception:
            continue

    return {"bw": sorted(bw), "bb80": sorted(bb80)}


def _compute_us_signals_today(prices: pd.Series) -> dict:
    """당일 미국 종목 매수 신호 여부 계산."""
    bw_today = False
    bb80_today = False

    if len(prices) >= 20:
        ma20 = prices.rolling(20).mean()
        std20 = prices.rolling(20).std()
        bw = (ma20 + 2 * std20 - (ma20 - 2 * std20)) / ma20
        if not pd.isna(bw.iloc[-1]):
            bw_today = bool(bw.iloc[-1] <= 0.15)

    if len(prices) >= 80:
        ma80 = prices.rolling(80).mean()
        std80 = prices.rolling(80).std()
        lower80 = ma80 - 2 * std80
        if not pd.isna(lower80.iloc[-1]):
            bb80_today = bool(prices.iloc[-1] <= lower80.iloc[-1])

    return {"bw_today": bw_today, "bb80_today": bb80_today}


def _build_stock_data(added_date: str, prices, buy_signals: dict, is_us: bool = False) -> dict:
    today_str = datetime.now().strftime("%Y-%m-%d")

    if prices is None or prices.empty:
        return {"error": "가격 데이터 없음", "buy_signals": {}}

    result = {
        "current_price": float(prices.iloc[-1]),
        "last_price_date": prices.index[-1].strftime("%Y-%m-%d"),
        "drawdown": {},
        "buy_signals": buy_signals,
    }

    start = pd.to_datetime(added_date)
    sub = prices[prices.index >= start]

    if not sub.empty:
        peak_series = sub.cummax()
        peak_price = float(peak_series.iloc[-1])
        peak_date = sub.idxmax().strftime("%Y-%m-%d")
        current_price = float(sub.iloc[-1])
        current_dd = (peak_price - current_price) / peak_price * 100 if peak_price > 0 else 0

        result["drawdown"] = {
            "peak_price": round(peak_price, 2),
            "peak_date": peak_date,
            "current_pct": round(current_dd, 1),
            "dd10": _find_crossings(sub, peak_series, 0.10),
            "dd12": _find_crossings(sub, peak_series, 0.12),
            "dd15": _find_crossings(sub, peak_series, 0.15),
        }

    if is_us:
        us_sigs = _compute_us_signals_today(prices)
        result["buy_signals"] = {
            "bw": [today_str] if us_sigs["bw_today"] else [],
            "bb80": [today_str] if us_sigs["bb80_today"] else [],
        }

    return result


def run_watchlist_signals() -> None:
    watchlist = _load_watchlist()
    kr_stocks = watchlist.get("kr", [])
    us_stocks = watchlist.get("us", [])

    output = {
        "updated": datetime.now().strftime("%Y-%m-%d"),
        "kr": {},
        "us": {},
    }

    if not kr_stocks and not us_stocks:
        logger.info("관심종목 없음 — watchlist_signals.json 초기화")
        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)
        return

    market_map = _get_market_map() if kr_stocks else {}
    one_year_ago = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")

    for stock in kr_stocks:
        code = str(stock.get("code", "")).zfill(6)
        name = stock.get("name", code)
        added = stock.get("added", one_year_ago)
        fetch_start = max(added, one_year_ago)

        logger.info(f"KR 관심종목: {code} {name}")
        prices = _fetch_kr_prices(code, fetch_start)
        signal_history = _scan_kr_signal_history(code)
        stock_data = _build_stock_data(added, prices, signal_history)
        stock_data["name"] = name
        stock_data["market"] = market_map.get(code, "")
        output["kr"][code] = stock_data
        time.sleep(0.3)

    for stock in us_stocks:
        ticker = stock.get("ticker", "").upper()
        name = stock.get("name", ticker)
        added = stock.get("added", one_year_ago)
        fetch_start = max(added, one_year_ago)

        logger.info(f"US 관심종목: {ticker} {name}")
        prices = _fetch_us_prices(ticker, fetch_start)
        stock_data = _build_stock_data(added, prices, {}, is_us=True)
        stock_data["name"] = name
        output["us"][ticker] = stock_data
        time.sleep(0.5)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    logger.info(
        f"watchlist_signals.json 저장 완료 (KR: {len(kr_stocks)}, US: {len(us_stocks)})"
    )
