"""KOSPI 주봉 RSI+MACD 신호 데이터 취득 및 JSON 저장."""
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import FinanceDataReader as fdr

logger = logging.getLogger(__name__)

RSI_PERIOD = 14
RSI_OVERSOLD = 30
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL_PERIOD = 9


def _rsi_last(close: pd.Series, period: int = 14) -> float | None:
    if len(close) < period + 1:
        return None
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / (avg_loss + 1e-10)
    return float((100 - 100 / (1 + rs)).iloc[-1])


def _macd_hist_last3(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    if len(close) < slow + signal:
        return None
    ema_f = close.ewm(span=fast, adjust=False).mean()
    ema_s = close.ewm(span=slow, adjust=False).mean()
    hist = (ema_f - ema_s) - (ema_f - ema_s).ewm(span=signal, adjust=False).mean()
    if len(hist) < 3:
        return None
    return float(hist.iloc[-3]), float(hist.iloc[-2]), float(hist.iloc[-1])


def fetch_and_save_kospi_signal(output_path: Path = None) -> None:
    if output_path is None:
        output_path = Path("docs/data/kospi_signal.json")

    logger.info("KOSPI 지수 데이터 취득 중 (1001, 2년)...")
    try:
        start = (datetime.now() - timedelta(days=730)).strftime("%Y-%m-%d")
        df = fdr.DataReader("1001", start=start)

        if df is None or df.empty:
            logger.warning("KOSPI 데이터 취득 실패: 빈 데이터")
            return

        df.columns = df.columns.str.capitalize()
        close_daily = df["Close"].dropna()

        # 일봉 → 주봉 리샘플
        close_weekly = close_daily.resample("W").last().dropna()

        rsi = _rsi_last(close_weekly, RSI_PERIOD)
        hist3 = _macd_hist_last3(close_weekly, MACD_FAST, MACD_SLOW, MACD_SIGNAL_PERIOD)

        today_str = datetime.now().strftime("%Y-%m-%d")
        signal_active = False
        result: dict = {"updated": today_str, "signal_active": signal_active}

        if rsi is not None:
            result["rsi"] = round(rsi, 1)

        if hist3 is not None:
            h2, h1, h0 = hist3
            result["macd_h2"] = round(h2, 2)
            result["macd_h1"] = round(h1, 2)
            result["macd_h0"] = round(h0, 2)
            result["macd_rising"] = bool(h0 > h1 > h2)

            if rsi is not None:
                signal_active = bool(rsi < RSI_OVERSOLD and h0 > h1 > h2)
                result["signal_active"] = signal_active

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        logger.info(
            f"kospi_signal.json 저장: 신호={'활성' if signal_active else '비활성'}, "
            f"RSI={result.get('rsi', 'N/A')}"
        )

    except Exception as e:
        logger.error(f"KOSPI 신호 계산 실패: {e}")
