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

RAG_HISTORY_START = os.environ.get("RAG_HISTORY_START", "2018-01-01")
RAG_HISTORY_END = os.environ.get("RAG_HISTORY_END", "2025-12-31")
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


def _normalize_action(action: str) -> str:
    return str(action or "hold").strip().lower()


def _allocation_to_shares(allocation_rub: float, price: float) -> int:
    if price <= 0:
        return 0
    shares = int(allocation_rub // price)
    return max(1, shares) if allocation_rub > 0 else 0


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
    if open_order is None or open_order.side != "buy":
        return results

    sl = open_order.stop_loss_price
    tp = open_order.take_profit_price
    trigger: str | None = None
    if sl is not None and current_price <= sl:
        trigger = "stop_loss"
    elif tp is not None and current_price >= tp:
        trigger = "take_profit"
    if trigger is None:
        return results

    qty = int(open_order.quantity)
    api_result = await _submit_to_exchange(secid=symbol, side="sell", quantity=qty)
    if not api_result.get("success"):
        write_system_log(
            "arenago",
            f"Failed to close position on {trigger}",
            level="ERROR",
            payload=json.dumps(api_result, ensure_ascii=False, default=str),
        )
        return results

    exit_price = float(api_result.get("price") or current_price)
    payload = _close_order(open_order, exit_price=exit_price, reason=trigger)
    results.append(payload)
    print(f"[arenago] Closed {symbol} via {trigger} @ {exit_price}")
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
        write_system_log(
            "arenago",
            "Startup sync skipped: ARENAGO_API_TOKEN not configured",
            level="WARNING",
        )
        return []

    try:
        positions = await client.get_positions()
    except (ArenaGoAPIError, asyncio.TimeoutError, aiohttp.ClientError) as exc:
        write_system_log(
            "arenago",
            "Startup sync failed: could not fetch positions",
            level="ERROR",
            payload=str(exc),
        )
        return []

    exchange_symbols = {
        str(p.get("secid", "")).upper()
        for p in positions
        if int(p.get("position") or 0) > 0
    }

    synced: list[dict[str, Any]] = []
    with SessionLocal() as session:
        db_open = session.scalars(
            select(OpenOrder).where(OpenOrder.status == "open")
        ).all()

        for order in db_open:
            sym = order.symbol.upper()
            if sym not in exchange_symbols:
                order.status = "closed"
                synced.append(
                    {**_order_to_dict(order), "sync_action": "closed_missing_on_exchange"}
                )
            else:
                synced.append({**_order_to_dict(order), "sync_action": "verified"})

        for pos in positions:
            sym = str(pos.get("secid", "")).upper()
            qty = int(pos.get("position") or 0)
            if qty <= 0:
                continue
            exists = any(
                o.symbol.upper() == sym and o.status == "open" for o in db_open
            )
            if not exists:
                avg_price = float(pos.get("average_price") or 0)
                session.add(
                    OpenOrder(
                        external_id=f"sync-{sym}-{uuid.uuid4().hex[:8]}",
                        symbol=sym,
                        side="buy",
                        quantity=float(qty),
                        price=avg_price or None,
                        status="open",
                    )
                )
                synced.append(
                    {
                        "symbol": sym,
                        "quantity": qty,
                        "price": avg_price,
                        "sync_action": "restored_from_exchange",
                    }
                )

        session.commit()

    write_system_log(
        "arenago",
        f"Startup sync complete: {len(synced)} record(s)",
        payload=json.dumps(synced, ensure_ascii=False, default=str),
    )
    return synced


async def _build_rag_for_watchlist(tickers: list[str]) -> None:
    if not RAG_REBUILD_ON_STARTUP:
        print("[arenago] RAG rebuild skipped (RAG_REBUILD_ON_STARTUP=0)")
        return

    os.makedirs("./data/vector_db", exist_ok=True)
    print(
        f"[Role 2] Стартовая инициализация RAG: {len(tickers)} активов "
        f"({RAG_HISTORY_START} — {RAG_HISTORY_END})..."
    )
    for ticker in tickers:
        print(f"Строим RAG-базу для: {ticker}")
        df = await fetch_moex_candles_async(ticker, RAG_HISTORY_START, RAG_HISTORY_END)
        build_vector_db(df, ticker=ticker)
        await asyncio.sleep(1)


async def on_startup() -> list[dict[str, Any]]:
    tickers = get_active_watchlist()
    print(f"[arenago] Active watchlist ({len(tickers)}): {', '.join(tickers)}")

    await _build_rag_for_watchlist(tickers)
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
        payload = {"status": "skipped", "reason": "missing symbol"}
        write_system_log("arenago", "No order placed", payload=json.dumps(payload))
        return payload

    open_position = _has_open_position(symbol)

    if action == "buy":
        if open_position is not None:
            payload = {
                "status": "skipped",
                "reason": "open position already exists",
                "symbol": symbol,
            }
            write_system_log(
                "arenago",
                "BUY skipped: duplicate position",
                payload=json.dumps(payload),
            )
            return payload

        price = float(market.get("price") or 0)
        quantity = _allocation_to_shares(float(risk.get("adjusted_quantity", 0)), price)
        if quantity < 1:
            payload = {"status": "skipped", "reason": "quantity too small", "symbol": symbol}
            write_system_log("arenago", "BUY skipped", payload=json.dumps(payload))
            return payload

        client = _get_client()
        print(
            f"[arenago] Отправка BUY: {symbol} x{quantity} "
            f"(бот={client.bot_name}, ~{risk.get('adjusted_quantity')} RUB)"
        )
        api_result = await _submit_to_exchange(
            secid=symbol, side="buy", quantity=quantity
        )
        if not api_result.get("success"):
            err = api_result.get("error", api_result)
            print(f"[arenago] BUY ОТКЛОНЁН биржей: {err}")
            write_system_log(
                "arenago",
                "BUY failed",
                level="ERROR",
                payload=json.dumps(api_result, ensure_ascii=False, default=str),
            )
            return {"status": "error", "symbol": symbol, **api_result}

        fill_price = float(api_result.get("price") or price)
        fill_qty = float(api_result.get("quantity") or quantity)
        external_id = f"arenago-{uuid.uuid4().hex[:12]}"
        sl = risk.get("stop_loss_price")
        tp = risk.get("take_profit_price")

        with SessionLocal() as session:
            session.add(
                OpenOrder(
                    external_id=external_id,
                    symbol=symbol,
                    side="buy",
                    quantity=fill_qty,
                    price=fill_price,
                    stop_loss_price=float(sl) if sl is not None else None,
                    take_profit_price=float(tp) if tp is not None else None,
                    status="open",
                )
            )
            session.add(
                Trade(
                    symbol=symbol,
                    side="buy",
                    quantity=fill_qty,
                    price=fill_price,
                    status="filled",
                )
            )
            session.commit()

        payload = {
            "status": "open",
            "symbol": symbol,
            "side": "buy",
            "quantity": fill_qty,
            "price": fill_price,
            "external_id": external_id,
            "stop_loss_price": sl,
            "take_profit_price": tp,
        }
        write_system_log(
            "arenago",
            "BUY order filled",
            payload=json.dumps(payload, ensure_ascii=False, default=str),
        )
        print(f"[arenago] BUY {symbol} x{fill_qty} @ {fill_price}")
        return payload

    if action == "sell":
        if open_position is None:
            payload = {
                "status": "skipped",
                "reason": "no open position to sell",
                "symbol": symbol,
            }
            write_system_log(
                "arenago",
                "SELL skipped: no position",
                payload=json.dumps(payload),
            )
            return payload

        qty = int(open_position.quantity)
        api_result = await _submit_to_exchange(secid=symbol, side="sell", quantity=qty)
        if not api_result.get("success"):
            write_system_log(
                "arenago",
                "SELL failed",
                level="ERROR",
                payload=json.dumps(api_result, ensure_ascii=False, default=str),
            )
            return {"status": "error", "symbol": symbol, **api_result}

        exit_price = float(api_result.get("price") or market.get("price") or 0)
        payload = _close_order(
            open_position,
            exit_price=exit_price,
            reason="manual_sell",
        )
        payload.update(
            {
                "side": "sell",
                "quantity": qty,
                "external_id": open_position.external_id,
            }
        )
        print(f"[arenago] SELL {symbol} x{qty} @ {exit_price}")
        return payload

    payload = {"status": "skipped", "reason": f"unknown action: {action}"}
    write_system_log("arenago", "No order placed", payload=json.dumps(payload))
    return payload
