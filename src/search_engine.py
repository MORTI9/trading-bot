import json
import chromadb
import pandas as pd
from embedder import normalize_window


def get_market_context_and_save(
    current_window_df: pd.DataFrame,
    ticker: str,
    output_path: str = None,
) -> str:
    if output_path is None:
        import os; output_path = os.path.join(os.environ.get("TRADING_BOT_DATA_DIR", "/data"), f"context_{ticker}.json")

    if current_window_df.empty or len(current_window_df) < 20:
        return json.dumps({"error": f"Not enough live data for {ticker}"})

    from embedder import VECTOR_DB_PATH; client = chromadb.PersistentClient(path=VECTOR_DB_PATH)
    # ИСПРАВЛЕНИЕ: Используем get_or_create_collection, чтобы бот не падал при отсутствии базы
    collection = client.get_or_create_collection(name=f"market_memory_{ticker}_v2")

    current_vector = normalize_window(current_window_df)
    results = collection.query(query_embeddings=[current_vector], n_results=5)

    precedents = []
    returns_pool = []

    if not results["ids"][0]:
        return json.dumps({"error": f"No historical precedents found for {ticker}"})

    for i in range(len(results["ids"][0])):
        metadata = results["metadatas"][0][i]
        distance = results["distances"][0][i]
        future_ret = metadata["future_return"]
        returns_pool.append(future_ret)

        similarity = round(1.0 - distance, 4)

        precedents.append(
            {
                "historical_date": metadata["timestamp"],
                "similarity_score": similarity,
                "subsequent_5_candles_return_pct": round(future_ret, 2),
                "historical_direction": "UP" if future_ret > 0 else "DOWN",
            }
        )

    upward_count = len([r for r in returns_pool if r > 0])
    win_rate = (upward_count / len(returns_pool)) * 100 if returns_pool else 0
    avg_return = sum(returns_pool) / len(returns_pool) if returns_pool else 0

    output_context = {
        "target_asset": ticker,
        "current_timestamp": str(current_window_df.iloc[-1]["begin"]),
        "statistical_summary": {
            "historical_precedents_found": len(precedents),
            "historical_upward_probability_pct": round(win_rate, 2),
            "average_expected_return_pct": round(avg_return, 2),
        },
        "detailed_precedents": precedents,
    }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output_context, f, indent=4, ensure_ascii=False)

    print(f"[Роль 2] Контекст {ticker} сохранен -> {output_path}")
    return json.dumps(output_context, indent=4, ensure_ascii=False)