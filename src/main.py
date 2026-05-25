"""
Sentinel-M core — event loop only.

Do not put business logic here. Edit src/modules/<role>.py instead.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

from database import init_db, write_system_log
from modules import (
    calculate_risk,
    execute_order,
    get_llm_decision,
    get_market_data,
    get_rag_context,
    on_startup,
)
from watchlists import FULL_WATCHLIST, DEV_WATCHLIST, get_active_watchlist

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("sentinel-m")

CYCLE_INTERVAL_SEC = int(os.environ.get("CYCLE_INTERVAL_SEC", "60"))
TICKER_PAUSE_SEC = float(os.environ.get("TICKER_PAUSE_SEC", "2"))


async def run_cycle() -> None:
    """Single Sentinel-M pipeline iteration."""
    watchlist = get_active_watchlist()
    logger.info("--- Cycle start (watchlist=%s, %s tickers) ---", 
                os.environ.get("WATCHLIST_MODE", "dev"), len(watchlist))

    for ticker in watchlist:
        logger.info("===> Запуск конвейера для: %s <===", ticker)
        try:
            market = await get_market_data(ticker)
            rag = await get_rag_context(market)
            decision = await get_llm_decision(market, rag)
            risk = await calculate_risk(decision, market)
            await execute_order(decision, risk, market)
            await asyncio.sleep(TICKER_PAUSE_SEC)
        except Exception as e:
            logger.error(
                "Ошибка при обработке %s (возможно нет данных): %s",
                ticker,
                e,
                exc_info=True,
            )

    logger.info("--- Cycle end ---")


async def main() -> None:
    init_db()
    watchlist = get_active_watchlist()
    mode = os.environ.get("WATCHLIST_MODE", "dev")

    await on_startup()
    logger.info(
        "Sentinel-M started mode=%s watchlist=%s interval=%ss full=%s dev=%s",
        mode,
        watchlist,
        CYCLE_INTERVAL_SEC,
        len(FULL_WATCHLIST),
        len(DEV_WATCHLIST),
    )
    write_system_log(
        "core",
        f"Bot started (mode={mode}, tickers={watchlist})",
        level="INFO",
    )

    while True:
        try:
            await run_cycle()
        except Exception:
            logger.exception("Cycle failed")
            write_system_log("core", "Cycle failed", level="ERROR")
        await asyncio.sleep(CYCLE_INTERVAL_SEC)


if __name__ == "__main__":
    asyncio.run(main())
