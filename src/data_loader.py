import asyncio
import aiohttp
import pandas as pd


async def fetch_moex_candles_async(
    ticker: str, start_date: str, end_date: str, timeframe: int = 24
) -> pd.DataFrame:
    url = f"https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/{ticker}/candles.json"
    all_candles = []
    start_index = 0

    print(f"[Роль 2] Запуск асинхронной загрузки данных для {ticker}...")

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
                        f"[Роль 2] Ошибка сети MOEX ISS: статус {response.status}"
                    )
                    break
                res_json = await response.json()

            data = res_json["candles"]["data"]
            columns = res_json["candles"]["columns"]

            if not data:
                break

            all_candles.extend(data)
            start_index += len(data)  # MOEX выдает максимум по 500 строк

    df = pd.DataFrame(all_candles, columns=columns)
    df = df[["begin", "open", "high", "low", "close", "volume"]]
    df["begin"] = pd.to_datetime(df["begin"])
    df = df.sort_values("begin").reset_index(drop=True)

    print(f"[Роль 2] Успешно загружено {len(df)} свечей для {ticker}.")
    return df