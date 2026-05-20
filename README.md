# Sentinel-M — инфраструктура (роль 1)

Адаптивный мультиагентный комплекс для ArenaGo. Этот репозиторий содержит **ядро**: БД, event loop, Docker/CI. Бизнес-логика ролей 2–5 живёт в `src/modules/`.

## Структура

```
src/
  main.py           # только цикл — не менять логику модулей здесь
  database.py       # SQLAlchemy, /data/trading_bot.db
  modules/
    market.py       # роль 2 — цены
    rag.py          # роль 2 — RAG-контекст
    llm.py          # роль 3 — ИИ-коллегия
    risk.py         # роль 4 — риск-менеджер
    arenago.py      # роль 5 — биржа + on_startup()
mocks/
  context.json      # локальная заглушка для RAG (опционально)
```

## Правила для команды

1. **Меняйте только свой файл** в `src/modules/`.
2. **Не ломайте сигнатуры** async-функций (имя, аргументы, тип возврата `dict`).
3. Пишите в БД через `database.py`: `SessionLocal`, модели, `write_system_log()`.
4. Порядок шагов в `main.py` → `run_cycle()` **фиксирован**.

## JSON-контракты между шагами

### 1. `get_market_data()` → роль 2 (`market.py`)

**Выход:**

```json
{
  "symbol": "SBER",
  "price": 285.4,
  "bid": 285.35,
  "ask": 285.45,
  "volume": 1250000,
  "timestamp": "2026-05-20T12:00:00Z"
}
```

| Поле | Тип | Обязательно |
|------|-----|-------------|
| `symbol` | string | да |
| `price` | number | да |
| `bid`, `ask`, `volume`, `timestamp` | — | рекомендуется |

---

### 2. `get_rag_context(market)` → роль 2 (`rag.py`)

**Вход:** объект из шага 1.

**Выход:**

```json
{
  "symbol": "SBER",
  "context": "текстовое описание похожих ситуаций в истории",
  "similar_patterns": 3,
  "historical_stats": {
    "avg_return_5d": 0.012,
    "volatility": 0.18
  }
}
```

Локальная разработка: положите `mocks/context.json` — `rag.py` подхватит его автоматически.

---

### 3. `get_llm_decision(market, rag)` → роль 3 (`llm.py`)

**Выход:**

```json
{
  "action": "buy",
  "symbol": "SBER",
  "reasoning": "обоснование коллегии",
  "confidence": 0.85,
  "agents": {
    "quant": { "vote": "buy", "confidence": 0.8 },
    "historian": { "vote": "hold", "confidence": 0.7 },
    "strategist": { "vote": "buy", "confidence": 0.9 }
  }
}
```

| `action` | Значение |
|----------|----------|
| `buy`, `sell`, `hold` | команда для риск-модуля |

---

### 4. `calculate_risk(decision)` → роль 4 (`risk.py`)

**Выход:**

```json
{
  "approved": true,
  "max_position_pct": 5.0,
  "stop_loss_pct": 2.0,
  "take_profit_pct": 4.0,
  "original_action": "buy",
  "adjusted_quantity": 10
}
```

Если `approved: false` — роль 5 не выставляет ордер.

---

### 5. `execute_order(decision, risk, market)` → роль 5 (`arenago.py`)

**Выход:**

```json
{
  "status": "filled",
  "symbol": "SBER",
  "side": "buy",
  "quantity": 10,
  "price": 285.4,
  "external_id": "arenago-order-123"
}
```

| `status` | Смысл |
|----------|--------|
| `skipped` | hold или риск отклонил |
| `mock_open` / `open` | ордер создан |
| `filled` | сделка исполнена → писать в `trades` |

---

### 6. `on_startup()` → роль 5 (`arenago.py`)

Вызывается **один раз** до цикла. Сейчас: читает `open_orders` из SQLite и логирует.

**Выход:** список ордеров:

```json
[
  {
    "id": 1,
    "external_id": null,
    "symbol": "SBER",
    "side": "buy",
    "quantity": 10,
    "price": 285.4,
    "status": "open"
  }
]
```

Роль 5 дописывает: сверку с ArenaGo, отмену «зависших», восстановление позиций.

---

## База данных (`/data/trading_bot.db`)

| Таблица | Кто пишет |
|---------|-----------|
| `price_history` | роль 2 |
| `llm_decisions` | роль 3 |
| `open_orders` | роль 5 |
| `trades` | роль 5 (после fill) |
| `system_logs` | все |

## Запуск

**Локально:**

```powershell
py -m pip install -r requirements.txt
$env:TRADING_BOT_DATA_DIR = ".\data"
$env:CYCLE_INTERVAL_SEC = "60"
py src\main.py
```

**Docker:**

```bash
docker build -t sentinel-m .
docker run -d -v /var/lib/trading-bot/data:/data --name trading-bot sentinel-m
```

## GitLab CI

- Переменная `ENABLE_OPS_BUTTONS=yes` (в `.gitlab-ci.yml` уже есть).
- Volume: `HOST_DATA_PATH:/data` при деплое.

## Переменные окружения

| Переменная | По умолчанию | Описание |
|------------|--------------|----------|
| `TRADING_BOT_DATA_DIR` | `/data` | каталог с `trading_bot.db` |
| `CYCLE_INTERVAL_SEC` | `60` | пауза между циклами |
