"""
Sentinel-M core — event loop only.

Do not put business logic here. Edit src/modules/<role>.py instead.
"""

from __future__ import annotations

import asyncio
import logging
import os

from database import init_db, write_system_log
from modules import (
    calculate_risk,
    execute_order,
    get_llm_decision,
    get_market_data,
    get_rag_context,
    on_startup,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("sentinel-m")

CYCLE_INTERVAL_SEC = int(os.environ.get("CYCLE_INTERVAL_SEC", "60"))


async def run_cycle() -> None:
    """Single Sentinel-M pipeline iteration (order is fixed)."""
    logger.info("--- Cycle start ---")
    market = await get_market_data()
    rag = await get_rag_context(market)
    decision = await get_llm_decision(market, rag)
    risk = await calculate_risk(decision, market)
    await execute_order(decision, risk, market)
    logger.info("--- Cycle end ---")


async def main() -> None:
    init_db()
    await on_startup()
    logger.info(
        "Sentinel-M started (interval=%ss). DB: see TRADING_BOT_DATA_DIR.",
        CYCLE_INTERVAL_SEC,
    )
    write_system_log("core", "Bot started", level="INFO")

    while True:
        try:
            await run_cycle()
        except Exception:
            logger.exception("Cycle failed")
            write_system_log("core", "Cycle failed", level="ERROR")
        await asyncio.sleep(CYCLE_INTERVAL_SEC)


if __name__ == "__main__":
    asyncio.run(main())
