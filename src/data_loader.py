import asyncio
import aiohttp
import pandas as pd


async def fetch_moex_candles_async(
    ticker: str, start_date: str, end_date: str, timeframe: int = 24
) -> pd.DataFrame:
    url = f"https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/{ticker}/candles.json"
    all_candles = []
    start_index = 0

    print(f"[Роль 2] Парсинг MOEX ISS: {ticker} ({start_date} - {end_date})...")

    async with aiohttp.ClientSession() as session:
        while True:
            params = {
                "from": start_date,
                "till": end_date,
                "interval": str(timeframe),
                "start": str(start_index),
            }

            async with session.get(url, params=params) as response:
                if response.status != 200:
                    print(
                        f"[Роль 2] Ошибка сети MOEX для {ticker}: статус {response.status}"
                    )
                    break
                res_json = await response.json()

            data = res_json["candles"]["data"]
            columns = res_json["candles"]["columns"]

            if not data:
                break

            all_candles.extend(data)
            start_index += len(data)

    if not all_candles:
        print(f"[Роль 2] ВНИМАНИЕ: Нет данных для {ticker} за этот период.")
        return pd.DataFrame()

    df = pd.DataFrame(all_candles, columns=columns)
    df = df[["begin", "open", "high", "low", "close", "volume"]]
    df["begin"] = pd.to_datetime(df["begin"])
    df = df.sort_values("begin").reset_index(drop=True)

    print(f"[Роль 2] Загружено {len(df)} свечей для {ticker}.")
    return df