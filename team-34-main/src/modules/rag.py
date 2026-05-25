"""
Role 2 (Data & RAG) — historical context for the LLM college.
"""
from __future__ import annotations
import json
import io
import pandas as pd
from typing import Any

from database import write_system_log
from search_engine import get_market_context_and_save

async def get_rag_context(market: dict[str, Any]) -> dict[str, Any]:
    ticker = market.get("symbol", "SBER")

    # Проверяем, пришли ли нам свежие свечи из market.py
    if "df_json" in market:
        # ИСПРАВЛЕНИЕ: Оборачиваем строку в io.StringIO, чтобы Pandas не искал файл
        df = pd.read_json(io.StringIO(market["df_json"]))
        print(f"[Role 2] RAG ищет исторические паттерны для {ticker}...")

        # Вызываем НАСТОЯЩУЮ функцию второго разработчика
        json_result = get_market_context_and_save(df, ticker)
        payload = json.loads(json_result)
    else:
        payload = {"error": "Нет данных для векторного поиска"}

    # Записываем результат в базу данных (требование DevOps)
    write_system_log("rag", "RAG context built", payload=json.dumps(payload, ensure_ascii=False))
    return payload