import asyncio
import aiohttp
import pandas as pd


async def fetch_moex_candles_async(
        ticker: str, start_date: str, end_date: str, timeframe: int = 10
) -> pd.DataFrame:
    url = f"https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/{ticker}/candles.json"
    all_candles = []
    start_index = 0

    print(f"[Роль 2] Парсинг MOEX ISS: {ticker} ({start_date} - {end_date})...")

    # 1. Увеличиваем системный таймаут для aiohttp
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        while True:
            params = {
                "from": start_date,
                "till": end_date,
                "interval": str(timeframe),
                "start": str(start_index),
            }

            # 2. ОБЯЗАТЕЛЬНАЯ пауза в 0.5 сек перед каждым запросом (защита от бана MOEX)
            await asyncio.sleep(0.5)

            res_json = None

            # 3. Система "Упрямый бот": делаем 3 попытки переподключения при обрыве связи
            for attempt in range(3):
                try:
                    async with session.get(url, params=params) as response:
                        if response.status != 200:
                            print(f"[Роль 2] Ошибка MOEX для {ticker}: {response.status}")
                            break
                        res_json = await response.json()
                        break  # Данные успешно получены, выходим из цикла попыток
                except Exception as e:
                    print(f"[Роль 2] Обрыв связи (попытка {attempt + 1}/3) {ticker}... Ждем 3 сек.")
                    await asyncio.sleep(3)  # Даем бирже "остыть" перед повтором

            # Если после 3 попыток данных так и нет - прерываем цикл для этой акции
            if not res_json or "candles" not in res_json:
                break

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