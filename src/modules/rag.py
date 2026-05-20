"""
Role 2 (Data & RAG) — historical context for the LLM college.

Replace with vector search / local history DB.
Dev shortcut: read mocks/context.json while this module is WIP.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from database import write_system_log

# Optional local mock file (not used in production loop by default).
MOCK_CONTEXT_PATH = Path(__file__).resolve().parents[2] / "mocks" / "context.json"


async def get_rag_context(market: dict[str, Any]) -> dict[str, Any]:
    await asyncio.sleep(1)

    if MOCK_CONTEXT_PATH.is_file():
        payload = json.loads(MOCK_CONTEXT_PATH.read_text(encoding="utf-8"))
        payload.setdefault("symbol", market.get("symbol", "UNKNOWN"))
    else:
        payload = {
            "symbol": market.get("symbol", "UNKNOWN"),
            "context": "Mock RAG: no significant news in last 24h.",
            "similar_patterns": 3,
            "historical_stats": {
                "avg_return_5d": 0.012,
                "volatility": 0.18,
            },
        }

    print("[mock] rag.get_rag_context: done")
    write_system_log("rag", "RAG context built", payload=json.dumps(payload))
    return payload
