import os
import chromadb
import numpy as np
import pandas as pd

DATA_DIR = os.environ.get("TRADING_BOT_DATA_DIR", "/data")
VECTOR_DB_PATH = os.path.join(DATA_DIR, "vector_db")
def normalize_window(window_df: pd.DataFrame) -> list:
    smoothed_closes = window_df["close"].rolling(window=3, min_periods=1).mean().values
    smoothed_volumes = window_df["volume"].rolling(window=3, min_periods=1).mean().values

    mean_c = np.mean(smoothed_closes)
    std_c = np.std(smoothed_closes)
    norm_closes = (
        (smoothed_closes - mean_c) / std_c
        if std_c > 0
        else np.zeros_like(smoothed_closes)
    )

    mean_v = np.mean(smoothed_volumes)
    std_v = np.std(smoothed_volumes)
    norm_volumes = (
        (smoothed_volumes - mean_v) / std_v
        if std_v > 0
        else np.zeros_like(smoothed_volumes)
    )

    return np.concatenate([norm_closes, norm_volumes]).tolist()


def build_vector_db(df: pd.DataFrame, ticker: str, window_size: int = 20):
    if df.empty or len(df) < window_size + 5:
        print(f"[Роль 2] Пропуск {ticker}: недостаточно исторических данных.")
        return

    client = chromadb.PersistentClient(path=VECTOR_DB_PATH)
    collection = client.get_or_create_collection(
        name=f"market_memory_{ticker}_v2", metadata={"hnsw:space": "cosine"}
    )

    # 1. СНАЧАЛА СОЗДАЕМ СПИСКИ
    embeddings = []
    metadatas = []
    ids = []

    # 2. ЗАПОЛНЯЕМ ИХ В ЦИКЛЕ
    for i in range(len(df) - window_size - 5):
        window = df.iloc[i : i + window_size]
        price_before = df.iloc[i + window_size - 1]["close"]
        price_after = df.iloc[i + window_size + 4]["close"]
        future_return = ((price_after - price_before) / price_before) * 100
        vector = normalize_window(window)

        embeddings.append(vector)
        metadatas.append({
                "timestamp": str(window.iloc[-1]["begin"]),
                "future_return": float(future_return),
            })
        ids.append(f"{ticker}_v2_{i}")

    # 3. ТЕПЕРЬ МОЖНО ПЕЧАТАТЬ И ПРОВЕРЯТЬ
    print(f"[DEBUG] Коллекция {ticker} готова. Записываю {len(embeddings)} векторов...")
    if not embeddings:
        print(f"[DEBUG] ОШИБКА: Список эмбеддингов пуст!")
        return
    embeddings = []
    metadatas = []
    ids = []
    if embeddings:
        # === НОВАЯ ЛОГИКА: Разбиваем сохранение на чанки по 5000 штук ===
        MAX_BATCH_SIZE = 5000
        for i in range(0, len(ids), MAX_BATCH_SIZE):
            batch_ids = ids[i: i + MAX_BATCH_SIZE]
            batch_embeddings = embeddings[i: i + MAX_BATCH_SIZE]
            batch_metadatas = metadatas[i: i + MAX_BATCH_SIZE]

            collection.add(
                embeddings=batch_embeddings,
                metadatas=batch_metadatas,
                ids=batch_ids
            )
        # === КОНЕЦ НОВОЙ ЛОГИКИ ===
        print(f"[Роль 2] База {ticker} (Cosine) обновлена. Паттернов: {len(embeddings)}")