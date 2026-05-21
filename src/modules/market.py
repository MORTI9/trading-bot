"""
Role 2 (Data) — market quotes / candles.
"""
from __future__ import annotations
import json
import pandas as pd
from typing import Any
from datetime import datetime, timedelta

from database import PriceHistory, SessionLocal, write_system_log
from data_loader import fetch_moex_candles_async


async def get_market_data() -> dict[str, Any]:
    ticker = "SBER"
    start_date = (datetime.now() - timedelta(days=40)).strftime("%Y-%m-%d")
    end_date = datetime.now().strftime("%Y-%m-%d")

    print(f"[Role 2] Качаем свежие данные MOEX для {ticker}...")
    df = await fetch_moex_candles_async(ticker, start_date, end_date)
    last_row = df.iloc[-1]

    payload: dict[str, Any] = {
        "symbol": ticker,
        "price": float(last_row["close"]),
        "volume": float(last_row["volume"]) if not pd.isna(last_row["volume"]) else 0.0,
        "timestamp": str(last_row["begin"]),
        "df_json": df.tail(20).to_json(),
        "high_prices": df["high"].tolist(),
        "low_prices": df["low"].tolist(),
        "close_prices": df["close"].tolist()
    }

    with SessionLocal() as session:
        session.add(
            PriceHistory(symbol=payload["symbol"], price=payload["price"], volume=payload["volume"], source="moex_api"))
        session.commit()

    write_system_log("market", "Market data fetched", payload=json.dumps(payload))
    return payload