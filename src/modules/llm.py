"""
Role 3 (LLM college) — Quant, Historian, Strategist via PolzaAI.

Replace with real multi-agent prompts. Store each agent in llm_decisions if needed.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from database import LLMDecision, SessionLocal, write_system_log


async def get_llm_decision(
    market: dict[str, Any],
    rag: dict[str, Any],
) -> dict[str, Any]:
    await asyncio.sleep(1)
    payload: dict[str, Any] = {
        "action": "hold",
        "symbol": market.get("symbol"),
        "reasoning": "Mock agents: neutral sentiment, low volatility.",
        "confidence": 0.62,
        "agents": {
            "quant": {"vote": "hold", "confidence": 0.55},
            "historian": {"vote": "hold", "confidence": 0.70},
            "strategist": {"vote": "hold", "confidence": 0.61},
        },
    }
    print("[mock] llm.get_llm_decision: done")

    with SessionLocal() as session:
        session.add(
            LLMDecision(
                agent="sentinel-m-mock",
                decision=str(payload["action"]),
                reasoning=str(payload["reasoning"]),
                confidence=float(payload["confidence"]),
            )
        )
        session.commit()

    write_system_log("llm", "LLM decision recorded", payload=json.dumps(payload))
    return payload
