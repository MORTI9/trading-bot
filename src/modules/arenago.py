"""
Role 5 (ArenaGo integrator) — order execution and recovery after reboot.

Implement on_startup() to sync open_orders with the exchange.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from database import OpenOrder, SessionLocal, write_system_log
from sqlalchemy import select

# Импорты от Роли 2 для создания базы
from data_loader import fetch_moex_candles_async
from embedder import build_vector_db

TARGET_WATCHLIST = [
    "LKOH", "SBER", "ROSN", "GAZP", "VTBR", "YDEX", "PLZL", "T", "NVTK",
    "X5", "GMKN", "MGNT", "ALRS", "AFLT", "CHMF", "NLMK", "MOEX", "SNGSP",
    "MTSS", "PIKK"
]
async def on_startup() -> list[dict[str, Any]]:
    """
    Called once before the event loop. Role 5: reconcile DB with ArenaGo.
    Returns a list of open orders loaded from /data (for logging / further sync).
    """
    await asyncio.sleep(0)

    os.makedirs("./data/vector_db", exist_ok=True)
    print(f"[Role 2] Стартовая инициализация: качаем историю для {len(TARGET_WATCHLIST)} активов...")

    for ticker in TARGET_WATCHLIST:
        print(f"Строим RAG-базу для: {ticker}")
        # Забираем исторические даты твоего друга: с 2018 по 2025
        df = await fetch_moex_candles_async(ticker, "2018-01-01", "2025-12-31")
        build_vector_db(df, ticker=ticker)
        await asyncio.sleep(1)

    restored: list[dict[str, Any]] = []

    with SessionLocal() as session:
        rows = session.scalars(
            select(OpenOrder).where(OpenOrder.status == "open")
        ).all()
        for order in rows:
            restored.append(
                {
                    "id": order.id,
                    "external_id": order.external_id,
                    "symbol": order.symbol,
                    "side": order.side,
                    "quantity": order.quantity,
                    "price": order.price,
                    "status": order.status,
                }
            )

    write_system_log(
        "arenago",
        f"Startup recovery: {len(restored)} open order(s) in DB",
        payload=json.dumps(restored),
    )
    print(f"[mock] arenago.on_startup: {len(restored)} open order(s) loaded from DB")
    return restored


async def execute_order(
    decision: dict[str, Any],
    risk: dict[str, Any],
    market: dict[str, Any],
) -> dict[str, Any]:
    await asyncio.sleep(1)
    action = decision.get("action", "hold")

    if not risk.get("approved") or action == "hold":
        payload: dict[str, Any] = {"status": "skipped", "reason": "hold or risk rejected"}
        print("[mock] arenago.execute_order: skipped")
        write_system_log("arenago", "No order placed", payload=json.dumps(payload))
        return payload

    payload = {
        "status": "mock_open",
        "symbol": market.get("symbol"),
        "side": action,
        "quantity": risk.get("adjusted_quantity", 10),
        "price": market.get("price"),
        "stop_loss_pct": risk.get("stop_loss_pct"),
    }
    print("[mock] arenago.execute_order: mock order recorded")

    with SessionLocal() as session:
        session.add(
            OpenOrder(
                symbol=str(payload["symbol"]),
                side=str(payload["side"]),
                quantity=float(payload["quantity"]),
                price=float(payload["price"]) if payload.get("price") else None,
                status="open",
            )
        )
        session.commit()

    write_system_log("arenago", "Mock order opened", payload=json.dumps(payload))
    return payload