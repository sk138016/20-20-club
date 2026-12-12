"""
기술적 신호 일일 실행 진입점.

신호가 발견된 경우 docs/data/signals/ 에 JSON 저장.
"""

import json
import logging
import math
import sys
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path

Path("logs").mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(
            f"logs/signals_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log",
            encoding="utf-8",
        ),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger(__name__)


class _NumpyEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.floating):
            return float(obj)
        if isinstance(obj, np.bool_):
            return bool(obj)
        return super().default(obj)


def _save_signals_for_web(signals: dict) -> None:
    """기술적 신호 결과를 docs/data/signals/ 에 날짜별 JSON 파일로 저장."""
    docs_dir = Path("docs/data/signals")
    docs_dir.mkdir(parents=True, exist_ok=True)

    date_str = signals["scan_date"]

    data_file = docs_dir / f"{date_str}.json"
    with open(data_file, "w", encoding="utf-8") as f:
        json.dump(signals, f, ensure_ascii=False, indent=2, cls=_NumpyEncoder)

    index_file = docs_dir / "index.json"
    if index_file.exists():
        with open(index_file, "r", encoding="utf-8") as f:
            index = json.load(f)
    else:
        index = {"dates": []}

    if date_str not in index["dates"]:
        index["dates"].append(date_str)
        index["dates"].sort(reverse=True)
        with open(index_file, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=2)

    logger.info(f"웹 데이터 저장: docs/data/signals/{date_str}.json")


def _update_club_signals_summary(signals: dict, docs_dir: Path) -> None:
    """20-20 Club 종목의 BW/BB80 신호 이력을 누적 갱신 (최근 180일 보관)."""
    summary_path = docs_dir / "club_signals_summary.json"
    date_str = signals["scan_date"]

    if summary_path.exists():
        with open(summary_path, "r", encoding="utf-8") as f:
            summary = json.load(f)
    else:
        summary = {"updated": "", "kr": {}}

    def _add_signal(entries: list, signal_key: str):
        for entry in entries:
            if not entry.get("is_2020_club"):
                continue
            code = entry["code"]
            if code not in summary["kr"]:
                summary["kr"][code] = {
                    "name": entry["name"],
                    "market": entry.get("market", ""),
                    "sig_bw": [],
                    "sig_b": [],
                }
            lst = summary["kr"][code].setdefault(signal_key, [])
            if date_str not in lst:
                lst.append(date_str)

    _add_signal(signals.get("A", []), "sig_bw")
    _add_signal(signals.get("B", []), "sig_b")

    # 180일 이전 항목 제거
    cutoff = (datetime.now() - timedelta(days=180)).strftime("%Y-%m-%d")
    for code in list(summary["kr"].keys()):
        summary["kr"][code]["sig_bw"] = [d for d in summary["kr"][code].get("sig_bw", []) if d >= cutoff]
        summary["kr"][code]["sig_b"] = [d for d in summary["kr"][code].get("sig_b", []) if d >= cutoff]
        if "sig_c" in summary["kr"][code]:
            summary["kr"][code]["sig_c"] = [d for d in summary["kr"][code]["sig_c"] if d >= cutoff]
        has_any = (summary["kr"][code].get("sig_bw") or summary["kr"][code].get("sig_b")
                   or summary["kr"][code].get("sig_c"))
        if not has_any:
            del summary["kr"][code]

    summary["updated"] = date_str

    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    logger.info(f"club_signals_summary.json 갱신: {len(summary['kr'])}개 종목")


def main():
    logger.info("=" * 60)
    logger.info("기술적 신호 스캐너 시작")
    logger.info("=" * 60)

    from technical_screener import run_technical_screener

    signals = None
    try:
        signals = run_technical_screener()
    except Exception as e:
        logger.error(f"기술적 신호 스캔 실패: {e}", exc_info=True)
        logger.warning("스캐너 실패 — 신호 데이터 저장 건너뜀, 나머지 작업 계속")

    if signals is not None:
        if signals["total"] == 0:
            logger.info("오늘 발동된 신호 없음 — 스캔 기록은 저장")
        else:
            logger.info(
                f"신호 발견 — A(BW15%): {len(signals['A'])}개 | B(BB80하단): {len(signals['B'])}개"
            )

        docs_dir = Path("docs/data/signals")

        _save_signals_for_web(signals)

        try:
            _update_club_signals_summary(signals, docs_dir.parent)
        except Exception as e:
            logger.warning(f"club_signals_summary 갱신 실패 (무시): {e}")

    logger.info("NASDAQ 마삼룰 데이터 취득 중...")
    try:
        from nasdaq_fetcher import fetch_and_save_nasdaq_rule
        fetch_and_save_nasdaq_rule()
    except Exception as e:
        logger.warning(f"NASDAQ 데이터 취득 실패 (무시): {e}")

    logger.info("KOSPI RSI+MACD 신호 취득 중...")
    try:
        from kospi_fetcher import fetch_and_save_kospi_signal
        fetch_and_save_kospi_signal()
    except Exception as e:
        logger.warning(f"KOSPI 신호 취득 실패 (무시): {e}")

    logger.info("관심종목 신호 계산 중...")
    try:
        from run_watchlist_signals import run_watchlist_signals
        run_watchlist_signals()
    except Exception as e:
        logger.warning(f"관심종목 신호 계산 실패 (무시): {e}")

    total = signals["total"] if signals else 0
    logger.info("=" * 60)
    logger.info(f"완료. 총 {total}개 신호 웹 저장")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
