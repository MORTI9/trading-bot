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
TARGET_WATCHLIST = [
    "LKOH", "SBER", "ROSN", "GAZP", "VTBR", "YDEX", "PLZL", "T", "NVTK",
    "X5", "GMKN", "MGNT", "ALRS", "AFLT", "CHMF", "NLMK", "MOEX", "SNGSP",
    "MTSS", "PIKK"
]
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("sentinel-m")

CYCLE_INTERVAL_SEC = int(os.environ.get("CYCLE_INTERVAL_SEC", "60"))


async def run_cycle() -> None:
    """Single Sentinel-M pipeline iteration."""
    logger.info("--- Cycle start ---")

    for ticker in TARGET_WATCHLIST:
        logger.info(f"===> Запуск конвейера для: {ticker} <===")
        try:
            market = await get_market_data(ticker)  # Передаем тикер в маркет!
            rag = await get_rag_context(market)
            decision = await get_llm_decision(market, rag)
            risk = await calculate_risk(decision, market)
            await execute_order(decision, risk, market)

            # Защита от бана: ждем 2 секунды перед запросом следующей акции
            await asyncio.sleep(2)

        except Exception as e:
            # Если по одной акции нет данных (как писал твой друг "Недостаточно данных"),
            # бот не упадет, а просто напишет ошибку и пойдет к следующей акции
            logger.error(f"Ошибка при обработке {ticker} (возможно нет данных): {e}")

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
