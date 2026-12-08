"""NASDAQ 마삼룰 데이터 취득 및 JSON 저장."""
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)


def compute_maru3_state(daily_ret: pd.Series) -> dict:
    """
    마삼룰 상태 머신 계산.
    - 불황 진입: 롤링 30일 내 -3% 이하 하락일 4회 이상
    - 불황 해제: 마지막 -3% 하락일 이후 60일 경과
    """
    neg3_set = set(
        daily_ret[daily_ret <= -3].index.normalize().strftime("%Y-%m-%d").tolist()
    )
    rows = [(d.strftime("%Y-%m-%d"), r) for d, r in daily_ret.items() if not pd.isna(r)]

    state = "정상"
    last_neg3_str = None
    buhwang_start = None

    for date_str, ret in rows:
        date = pd.to_datetime(date_str)

        if ret <= -3:
            last_neg3_str = date_str

        if state == "정상":
            window_start = (date - timedelta(days=30)).strftime("%Y-%m-%d")
            count = sum(1 for d in neg3_set if window_start < d <= date_str)
            if count >= 4:
                state = "불황"
                buhwang_start = date_str
        else:  # 불황
            if last_neg3_str:
                days_since = (date - pd.to_datetime(last_neg3_str)).days
                if days_since >= 60:
                    state = "정상"
                    buhwang_start = None

    today_str = rows[-1][0] if rows else datetime.now().strftime("%Y-%m-%d")
    today_dt = pd.to_datetime(today_str)
    w30_start = (today_dt - timedelta(days=30)).strftime("%Y-%m-%d")
    count30 = sum(1 for d in neg3_set if w30_start < d <= today_str)

    cutoff90 = (today_dt - timedelta(days=90)).strftime("%Y-%m-%d")
    neg3_90d = sorted(d for d in neg3_set if d >= cutoff90)

    result = {
        "updated": today_str,
        "state": state,
        "count_last_30d": count30,
        "last_neg3_date": last_neg3_str,
        "neg3_dates_90d": neg3_90d,
    }

    if state == "불황" and last_neg3_str:
        recovery_dt = pd.to_datetime(last_neg3_str) + timedelta(days=60)
        days_left = (recovery_dt - today_dt).days
        result["buhwang_start"] = buhwang_start
        result["recovery_target"] = recovery_dt.strftime("%Y-%m-%d")
        result["days_to_recovery"] = max(0, days_left)

    return result


def fetch_and_save_nasdaq_rule(output_path: Path = None) -> None:
    if output_path is None:
        output_path = Path("docs/data/nasdaq_rule.json")

    logger.info("NASDAQ 데이터 취득 중 (^IXIC, 6개월)...")
    try:
        ticker = yf.Ticker("^IXIC")
        hist = ticker.history(period="6mo", interval="1d")

        if hist.empty:
            logger.warning("NASDAQ 데이터 취득 실패: 빈 데이터")
            return

        closes = hist["Close"]
        daily_ret = closes.pct_change() * 100

        result = compute_maru3_state(daily_ret)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        logger.info(
            f"nasdaq_rule.json 저장: 상태={result['state']}, "
            f"최근30일 -3%횟수={result['count_last_30d']}"
        )

    except Exception as e:
        logger.error(f"NASDAQ 데이터 처리 실패: {e}")
