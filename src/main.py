"""
Sentinel-M core — event loop only.
"""
from __future__ import annotations
from data_loader import fetch_moex_candles_async
from datetime import datetime
import asyncio
import logging
import os
from pathlib import Path
from datetime import datetime
from database import init_db, write_system_log, SessionLocal, OpenOrder
from sqlalchemy import select
from modules.arenago import _check_sl_tp

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass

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

CYCLE_INTERVAL_SEC = int(os.environ.get("CYCLE_INTERVAL_SEC", "180"))
TICKER_PAUSE_SEC = float(os.environ.get("TICKER_PAUSE_SEC", "2"))
GLOBAL_COOLDOWNS: dict[str, datetime.date] = {}
def get_owned_symbols() -> set[str]:
    """Возвращает список тикеров, которые сейчас есть в портфеле."""
    with SessionLocal() as session:
        orders = session.scalars(select(OpenOrder).where(OpenOrder.status == "open")).all()
        return {o.symbol.upper() for o in orders}


async def _process_owned_ticker(ticker: str) -> None:
    """Проверка актуальных стопов с ЖИВОЙ ценой."""
    try:
        # ЗАПРАШИВАЕМ СВЕЖИЕ ДАННЫЕ С БИРЖИ (сегодняшний день)
        today = datetime.now().strftime("%Y-%m-%d")
        df = await fetch_moex_candles_async(ticker, today, today, timeframe=1)

        if df.empty:
            logger.warning(f"Данные по {ticker} недоступны, используем старые.")
            market = await get_market_data(ticker)
        else:
            # Получаем последнюю цену закрытия из свежих данных
            current_price = float(df.iloc[-1]["close"])
            market = {"symbol": ticker, "price": current_price}

        logger.info(f"Проверка {ticker}: Цена с биржи = {market['price']}")

        # Напрямую вызываем проверку стопов из arenago.py с актуальным словарем
        result = await _check_sl_tp(market)

        # Карантин после стоп-лосса
        if result and result[-1].get("status") == "closed" and result[-1].get("reason") == "stop_loss":
            today_date = datetime.now().date()
            GLOBAL_COOLDOWNS[ticker.upper()] = today_date
            logger.warning("⚠️ Актив %s поймал Стоп-Лосс! Отправлен в карантин до завтра.", ticker)

        await asyncio.sleep(TICKER_PAUSE_SEC)
    except Exception as e:
        logger.error("Ошибка при проверке портфеля %s: %s", ticker, e, exc_info=True)
async def _process_new_ticker(ticker: str) -> None:
    """Полный цикл с нейросетями для поиска новых точек входа."""
    try:
        if ticker.upper() in GLOBAL_COOLDOWNS and GLOBAL_COOLDOWNS[ticker.upper()] == datetime.now().date():
            return

        market = await get_market_data(ticker)
        rag = await get_rag_context(market)

        # Этот вызов теперь безопасен, он никогда не выбросит Exception наружу
        decision = await get_llm_decision(market, rag)

        risk = await calculate_risk(decision, market)
        await execute_order(decision, risk, market)
    except Exception as e:
        logger.error("Ошибка при поиске входа %s: %s", ticker, e, exc_info=True)
async def run_cycle() -> None:
    """Single Sentinel-M pipeline iteration."""
    watchlist = get_active_watchlist()
    owned_symbols = get_owned_symbols()

    # Разделяем акции на две группы
    owned_tickers = [t for t in watchlist if t.upper() in owned_symbols]
    new_tickers = [t for t in watchlist if t.upper() not in owned_symbols]

    logger.info("--- Cycle start ---")

    # ФАЗА 1: Анализ уже купленных акций
    logger.info("===> ФАЗА 1: Анализ текущего портфеля (%s активов) <===", len(owned_tickers))
    for ticker in owned_tickers:
        await _process_owned_ticker(ticker)

    # ФАЗА 2: Поиск новых точек входа
    logger.info("===> ФАЗА 2: Поиск новых сделок на рынке (%s активов) <===", len(new_tickers))
    for ticker in new_tickers:
        await _process_new_ticker(ticker)

    logger.info("--- Cycle end ---")

async def main() -> None:
    init_db()
    watchlist = get_active_watchlist()
    mode = os.environ.get("WATCHLIST_MODE", "dev")

    await on_startup()
    logger.info("Sentinel-M started mode=%s", mode)
    write_system_log("core", f"Bot started (mode={mode})", level="INFO")

    while True:
        try:
            await run_cycle()  # Бот выполняет весь цикл
        except Exception:
            logger.exception("Cycle failed")
            write_system_log("core", "Cycle failed", level="ERROR")

        # Бот ОБЯЗАН ждать здесь ровно столько, сколько указано в CYCLE_INTERVAL_SEC
        logger.info(f"Цикл завершен, спим {CYCLE_INTERVAL_SEC} секунд...")
        await asyncio.sleep(CYCLE_INTERVAL_SEC)

if __name__ == "__main__":
    asyncio.run(main())