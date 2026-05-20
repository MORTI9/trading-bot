"""
Role 4 (Risk / TAU) — position sizing, stop-loss, turnover targets.

Replace with mathematical risk engine.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from database import write_system_log


async def calculate_risk(decision: dict[str, Any]) -> dict[str, Any]:
    await asyncio.sleep(1)
    action = decision.get("action", "hold")
    approved = action in ("buy", "sell", "hold")
    payload: dict[str, Any] = {
        "approved": approved,
        "max_position_pct": 5.0,
        "stop_loss_pct": 2.0,
        "take_profit_pct": 4.0,
        "original_action": action,
        "adjusted_quantity": 10 if action in ("buy", "sell") else 0,
    }
    print("[mock] risk.calculate_risk: done")
    write_system_log("risk", "Risk check completed", payload=json.dumps(payload))
    return payload
