"""
Role 5 (ArenaGo integrator) — order execution and recovery after reboot.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from typing import Any

import aiohttp

from arenago_client import ArenaGoAPIError, ArenaGoClient
from database import OpenOrder, SessionLocal, Trade, write_system_log
from data_loader import fetch_moex_candles_async
from embedder import build_vector_db
from sqlalchemy import select
from watchlists import get_active_watchlist

_client: ArenaGoClient | None = None

RAG_HISTORY_START = os.environ.get("RAG_HISTORY_START", "2026-02-01")
RAG_HISTORY_END = os.environ.get("RAG_HISTORY_END", "2026-05-25")
RAG_REBUILD_ON_STARTUP = os.environ.get("RAG_REBUILD_ON_STARTUP", "1").lower() in (
    "1",
    "true",
    "yes",
)


def _get_client() -> ArenaGoClient:
    global _client
    if _client is None:
        _client = ArenaGoClient()
    return _client

async def get_real_balance() -> float:
    """Запрашивает реальный остаток кэша на бирже."""
    client = _get_client()
    if not client.configured:
        return 1000000.0
    try:
        bots = await client.get_bots()
        for b in bots:
            if b.get("name") == client.bot_name:
                # Возвращаем свободные деньги, которые можно тратить
                return float(b.get("cash_balance") or 0.0)
    except Exception as e:
        print(f"[arenago] Ошибка получения баланса: {e}")
    return 1000000.0
def _normalize_action(action: str) -> str:
    return str(action or "hold").strip().lower()


def _allocation_to_shares(symbol: str, allocation_rub: float, price: float) -> int:
    if price <= 0: return 0

    # Лотность акций на Мосбирже (сколько акций в 1 лоте)
    # Если в списке нет — значит, 1 акция = 1 лот
    LOT_SIZES = {
        "SBER": 10, "GAZP": 10, "ALRS": 10,
        "AFLT": 10, "MTSS": 10, "NLMK": 10, "MOEX": 10,
        "SNGSP": 100, "PIKK": 10, "GMKN": 1
    }

    lot_size = LOT_SIZES.get(symbol.upper(), 1)

    # Цена ОДНОГО лота
    price_per_lot = price * lot_size

    # Сколько лотов мы можем купить на наш бюджет
    lots_to_buy = int(allocation_rub // price_per_lot)

    # Защита: всегда покупаем хотя бы 1 лот, если бюджет позволяет
    final_quantity = max(1, lots_to_buy)

    print(
        f"[DEBUG] {symbol}: План {allocation_rub:,.0f} руб. Цена акции {price}. Лот={lot_size} шт. Цена лота {price_per_lot:.2f}. Покупаем {final_quantity} лотов.")

    return final_quantity
def _order_to_dict(order: OpenOrder) -> dict[str, Any]:
    return {
        "id": order.id,
        "external_id": order.external_id,
        "symbol": order.symbol,
        "side": order.side,
        "quantity": order.quantity,
        "price": order.price,
        "stop_loss_price": order.stop_loss_price,
        "take_profit_price": order.take_profit_price,
        "status": order.status,
    }


def _has_open_position(symbol: str) -> OpenOrder | None:
    with SessionLocal() as session:
        return session.scalars(
            select(OpenOrder).where(
                OpenOrder.symbol == symbol,
                OpenOrder.status == "open",
            )
        ).first()


def _close_order(
    order: OpenOrder,
    *,
    exit_price: float,
    reason: str,
) -> dict[str, Any]:
    with SessionLocal() as session:
        db_order = session.get(OpenOrder, order.id)
        if db_order is None or db_order.status != "open":
            return {"status": "skipped", "reason": "order already closed"}

        db_order.status = "closed"
        session.add(
            Trade(
                symbol=db_order.symbol,
                side="sell" if db_order.side == "buy" else "buy",
                quantity=float(db_order.quantity),
                price=float(exit_price),
                status="filled",
            )
        )
        session.commit()
        payload = {
            "status": "closed",
            "symbol": db_order.symbol,
            "reason": reason,
            "exit_price": exit_price,
            "order_id": db_order.id,
        }
    write_system_log(
        "arenago",
        f"Position closed: {reason}",
        payload=json.dumps(payload, ensure_ascii=False),
    )
    return payload


async def _submit_to_exchange(
    *,
    secid: str,
    side: str,
    quantity: int,
) -> dict[str, Any]:
    client = _get_client()
    if not client.configured:
        return {"success": False, "error": "ARENAGO_API_TOKEN is not set"}
    direction = "B" if side == "buy" else "S"
    try:
        return await client.submit_order(
            secid=secid,
            direction=direction,
            quantity=quantity,
        )
    except asyncio.TimeoutError:
        return {"success": False, "error": "ArenaGo API timeout"}
    except aiohttp.ClientError as exc:
        return {"success": False, "error": f"ArenaGo network error: {exc}"}


async def _check_sl_tp(market: dict[str, Any]) -> list[dict[str, Any]]:
    symbol = str(market.get("symbol", "")).upper()
    current_price = float(market.get("price") or 0)
    if not symbol or current_price <= 0:
        return []

    results: list[dict[str, Any]] = []
    open_order = _has_open_position(symbol)

    # Если позиции нет — проверять нечего
    if open_order is None:
        return results
    print(f"[ПОРТФЕЛЬ] {symbol} | Текущая цена: {current_price} | SL: {open_order.stop_loss_price} | TP: {open_order.take_profit_price}")
    sl = open_order.stop_loss_price
    tp = open_order.take_profit_price
    trigger: str | None = None
    close_side = "sell"  # По умолчанию закрываем лонг продажей

    # Логика для ЛОНГА (мы купили)
    if open_order.side == "buy":
        if sl is not None and current_price <= sl:
            trigger = "stop_loss"
        elif tp is not None and current_price >= tp:
            trigger = "take_profit"
        close_side = "sell"  # Закрываем продажей

    # Логика для ШОРТА (мы продали в долг)
    elif open_order.side == "sell":
        if sl is not None and current_price >= sl:  # В шорте СТОП срабатывает при росте цены!
            trigger = "stop_loss"
        elif tp is not None and current_price <= tp:  # А ТЕЙК — при падении
            trigger = "take_profit"
        close_side = "buy"  # Закрываем шорт откупом (покупкой)

    if trigger is None:
        return results

        # === НОВЫЙ БЛОК: КАСКАДНЫЙ ТЕЙК-ПРОФИТ (80 / 20) ===
    if trigger == "take_profit" and not str(open_order.external_id).endswith("-remaining"):
        qty_to_sell = int(open_order.quantity * 0.8)  # Берем 80% от позиции
        if qty_to_sell >= 1:
            qty_remaining = open_order.quantity - qty_to_sell
            print(f"[arenago] Каскад Тейк-Профит для {symbol}! Закрываем 80% ({qty_to_sell} лотов)...")

            api_result = await _submit_to_exchange(secid=symbol, side=close_side, quantity=qty_to_sell)
            if api_result.get("success"):
                fill_price = float(api_result.get("price") or current_price)

                with SessionLocal() as session:
                    db_order = session.get(OpenOrder, open_order.id)
                    if db_order:
                        db_order.quantity = qty_remaining
                        # 1. Переносим Стоп-Лосс в цену входа (БЕЗУБЫТОК)
                        db_order.stop_loss_price = db_order.price

                        # 2. Отодвигаем Тейк-Профит выше для оставшихся 20%
                        dist = abs(open_order.take_profit_price - db_order.price)
                        if open_order.side == "buy":
                            db_order.take_profit_price = current_price + (dist * 1.5)
                        else:
                            db_order.take_profit_price = current_price - (dist * 1.5)

                        # Помечаем, что это остаток, чтобы не каскадировать его снова
                        db_order.external_id = f"{db_order.external_id}-remaining"
                        session.add(Trade(symbol=symbol, side=close_side, quantity=float(qty_to_sell), price=fill_price,
                                          status="filled"))
                        session.commit()

                print(
                    f"[arenago] Каскад выполнен! 80% закрыто по {fill_price}. Остаток {qty_remaining} переведен в БЕЗУБЫТОК (SL={open_order.price}) со сверхцелью TP={db_order.take_profit_price}")
                return [{"status": "partial", "symbol": symbol, "reason": "partial_tp"}]
        # === КОНЕЦ НОВОГО БЛОКА ===

    qty = int(open_order.quantity)

    # ВОТ ЭТА СТРОКА БЫЛА ПРОПУЩЕНА: Отправляем приказ на биржу
    api_result = await _submit_to_exchange(secid=symbol, side=close_side, quantity=qty)

    # Если биржа вернула ошибку, прерываем закрытие
    if not api_result.get("success"):
        return results

    exit_price = float(api_result.get("price") or current_price)
    payload = _close_order(open_order, exit_price=exit_price, reason=trigger)
    results.append(payload)
    print(f"[arenago] Closed {open_order.side.upper()} {symbol} via {trigger} @ {exit_price}")
    return results
async def _validate_arenago_bot() -> None:
    """Проверяет, что ARENAGO_BOT_NAME существует в аккаунте."""
    client = _get_client()
    if not client.configured:
        print("[arenago] ARENAGO_API_TOKEN не задан — торговля на бирже отключена")
        return
    try:
        bots = await client.get_bots()
        names = [str(b.get("name", "")) for b in bots]
        if client.bot_name not in names:
            print(
                f"[arenago] ОШИБКА: бот '{client.bot_name}' не найден на ArenaGo. "
                f"Доступные: {names}. Задайте ARENAGO_BOT_NAME в .env"
            )
            write_system_log(
                "arenago",
                "Invalid ARENAGO_BOT_NAME",
                level="ERROR",
                payload=json.dumps({"wanted": client.bot_name, "available": names}),
            )
        else:
            cash = next(
                (b.get("cash_balance") for b in bots if b.get("name") == client.bot_name),
                None,
            )
            print(f"[arenago] Бот '{client.bot_name}' OK, cash={cash}")
    except (ArenaGoAPIError, asyncio.TimeoutError, aiohttp.ClientError) as exc:
        print(f"[arenago] Не удалось проверить список ботов: {exc}")


async def _sync_db_with_exchange() -> list[dict[str, Any]]:
    client = _get_client()
    if not client.configured:
        write_system_log("arenago", "Startup sync skipped: ARENAGO_API_TOKEN not configured", level="WARNING")
        return []

    try:
        positions = await client.get_positions()
    except (ArenaGoAPIError, asyncio.TimeoutError, aiohttp.ClientError) as exc:
        write_system_log("arenago", "Startup sync failed: could not fetch positions", level="ERROR", payload=str(exc))
        return []

    exchange_symbols = {str(p.get("secid", "")).upper() for p in positions if float(p.get("position") or 0) != 0}

    synced: list[dict[str, Any]] = []
    with SessionLocal() as session:
        db_open = session.scalars(select(OpenOrder).where(OpenOrder.status == "open")).all()

        for order in db_open:
            sym = order.symbol.upper()
            if sym not in exchange_symbols:
                order.status = "closed"
                synced.append({**_order_to_dict(order), "sync_action": "closed_missing_on_exchange"})
            else:
                synced.append({**_order_to_dict(order), "sync_action": "verified"})

        for pos in positions:
            sym = str(pos.get("secid", "")).upper()
            raw_qty = float(pos.get("position") or 0)
            if raw_qty == 0:
                continue

            # === ИСПРАВЛЕНИЕ: ОПРЕДЕЛЯЕМ ШОРТ ИЛИ ЛОНГ ===
            side = "buy" if raw_qty > 0 else "sell"
            qty = abs(raw_qty)

            exists = any(o.symbol.upper() == sym and o.status == "open" for o in db_open)
            if not exists:
                avg_price = float(pos.get("average_price") or 0)

                # === ИСПРАВЛЕНИЕ: ВОССТАНАВЛИВАЕМ ЖЕСТКИЕ СТОПЫ ===
                sl_price, tp_price = None, None
                if avg_price > 0:
                    sl_dist = avg_price * 0.008  # 0.8%
                    tp_dist = avg_price * 0.012  # 1.2%
                    if side == "buy":
                        sl_price, tp_price = round(avg_price - sl_dist, 2), round(avg_price + tp_dist, 2)
                    else:
                        sl_price, tp_price = round(avg_price + sl_dist, 2), round(avg_price - tp_dist, 2)

                session.add(
                    OpenOrder(
                        external_id=f"sync-{sym}-{uuid.uuid4().hex[:8]}",
                        symbol=sym, side=side, quantity=qty, price=avg_price or None,
                        stop_loss_price=sl_price, take_profit_price=tp_price, status="open",
                    )
                )
                synced.append(
                    {"symbol": sym, "quantity": qty, "price": avg_price, "sync_action": "restored_from_exchange"})

        session.commit()
    return synced


async def _build_rag_for_watchlist(tickers: list[str]) -> None:
    DATA_DIR = os.environ.get("TRADING_BOT_DATA_DIR", "/data")
    vector_db_path = os.path.join(DATA_DIR, "vector_db")

    if os.path.exists(vector_db_path) and len(os.listdir(vector_db_path)) > 0:
        print("[arenago] База данных истории уже существует. Скачивание пропущено.")
        return

    # === ИСПРАВЛЕНИЕ: Убрали хардкод пути, который мог сломать докер ===
    os.makedirs(vector_db_path, exist_ok=True)

    print(f"[Role 2] Стартовая инициализация RAG: {len(tickers)} активов ({RAG_HISTORY_START} — {RAG_HISTORY_END})...")
    for ticker in tickers:
        print(f"Строим RAG-базу для: {ticker}")
        df = await fetch_moex_candles_async(ticker, RAG_HISTORY_START, RAG_HISTORY_END)
        build_vector_db(df, ticker=ticker)
        await asyncio.sleep(1)
async def on_startup() -> list[dict[str, Any]]:
    tickers = get_active_watchlist()
    print(f"[arenago] Active watchlist ({len(tickers)}): {', '.join(tickers)}")


    await _validate_arenago_bot()

    restored: list[dict[str, Any]] = []
    with SessionLocal() as session:
        rows = session.scalars(
            select(OpenOrder).where(OpenOrder.status == "open")
        ).all()
        for order in rows:
            restored.append(_order_to_dict(order))

    write_system_log(
        "arenago",
        f"Startup recovery: {len(restored)} open order(s) in DB",
        payload=json.dumps(restored, ensure_ascii=False),
    )

    await _sync_db_with_exchange()

    with SessionLocal() as session:
        rows = session.scalars(
            select(OpenOrder).where(OpenOrder.status == "open")
        ).all()
        restored = [_order_to_dict(o) for o in rows]

    print(f"[arenago] on_startup: {len(restored)} open order(s) after sync")
    return restored


async def execute_order(
        decision: dict[str, Any],
        risk: dict[str, Any],
        market: dict[str, Any],
) -> dict[str, Any]:
    action = _normalize_action(decision.get("action", "hold"))
    symbol = str(decision.get("symbol") or market.get("symbol") or "").upper()

    # 1. ПРОВЕРКА СТОП-ЛОССОВ И ТЕЙК-ПРОФИТОВ
    # Если цена достигла цели, сделка закроется здесь, и дальше код не пойдет.
    sl_tp_results = await _check_sl_tp(market)
    if sl_tp_results:
        return sl_tp_results[-1]

    if not risk.get("approved") or action == "hold":
        payload: dict[str, Any] = {
            "status": "skipped",
            "reason": "hold or risk rejected",
            "symbol": symbol,
        }
        write_system_log("arenago", "No order placed", payload=json.dumps(payload))
        return payload

    if not symbol:
        return {"status": "skipped", "reason": "missing symbol"}

    open_position = _has_open_position(symbol)

    # === ЛОГИКА ДЛЯ УЖЕ ОТКРЫТОЙ ПОЗИЦИИ ===
    # === ЛОГИКА ДЛЯ УЖЕ ОТКРЫТОЙ ПОЗИЦИИ ===
    if open_position is not None:
        # ДОБАВЛЕНО: получаем текущую цену из market
        current_price = float(market.get("price") or 0)

        reason = (f"Акция {symbol} уже в портфеле (Текущая цена: {current_price}, "
                  f"Стоп: {open_position.stop_loss_price}, Тейк: {open_position.take_profit_price}). "
                  f"Ждем отработки.")
        print(f"[arenago] {reason}")
        return {"status": "skipped", "reason": reason}

    # === ЛОГИКА ДЛЯ НОВОЙ ПОЗИЦИИ (если в портфеле её нет) ===
    if action == "buy":
        return await _open_new_position(symbol, "buy", risk, market)
    elif action == "sell":
        return await _open_new_position(symbol, "sell", risk, market)

    return {"status": "skipped", "reason": f"unknown action: {action}"}


# --- НОВАЯ ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ (Вставь её перед execute_order) ---
async def _open_new_position(symbol: str, side: str, risk: dict, market: dict) -> dict:
    price = float(market.get("price") or 0)
    limit_rub = float(risk.get("adjusted_quantity", 0)) # Убрал опечатку с qlimit_rub
    quantity = _allocation_to_shares(symbol, limit_rub, price)

    if quantity < 1:
        return {"status": "skipped", "reason": "quantity too small", "symbol": symbol}

    client = _get_client()
    print(f"[arenago] Отправка OPEN {side.upper()}: {symbol} x{quantity} лотов (бот={client.bot_name})")

    api_result = await _submit_to_exchange(secid=symbol, side=side, quantity=quantity)
    if not api_result.get("success"):
        return {"status": "error", "symbol": symbol, **api_result}

    fill_price = float(api_result.get("price") or price)
    external_id = f"arenago-{uuid.uuid4().hex[:12]}"

    with SessionLocal() as session:
        session.add(OpenOrder(
            external_id=external_id, symbol=symbol, side=side, quantity=quantity,
            price=fill_price, stop_loss_price=risk.get("stop_loss_price"),
            take_profit_price=risk.get("take_profit_price"), status="open"
        ))
        session.add(Trade(symbol=symbol, side=side, quantity=quantity, price=fill_price, status="filled"))
        session.commit()

    print(f"[arenago] OPEN {side.upper()} {symbol} x{quantity} @ {fill_price}")
    return {"status": "open", "symbol": symbol, "side": side}