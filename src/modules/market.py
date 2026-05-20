"""
Role 2 (Data) — market quotes / candles.

Replace the mock body with ArenaGo or exchange API calls.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from database import PriceHistory, SessionLocal, write_system_log


async def get_market_data() -> dict[str, Any]:
    await asyncio.sleep(1)
    payload: dict[str, Any] = {
        "symbol": "SBER",
        "price": 285.40,
        "bid": 285.35,
        "ask": 285.45,
        "volume": 1_250_000,
        "timestamp": "2026-05-20T12:00:00Z",
    }
    print("[mock] market.get_market_data: done")

    with SessionLocal() as session:
        session.add(
            PriceHistory(
                symbol=str(payload["symbol"]),
                price=float(payload["price"]),
                volume=float(payload["volume"]) if payload.get("volume") else None,
                source="mock",
            )
        )
        session.commit()

    write_system_log("market", "Market data fetched", payload=json.dumps(payload))
    return payload
