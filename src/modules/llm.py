"""
Role 3 (LLM college) — Quant, Historian, Strategist via PolzaAI.
"""

from __future__ import annotations

import os
import json
import asyncio
import logging
from typing import Any, Literal
from pydantic import BaseModel, Field
from openai import AsyncOpenAI

from database import LLMDecision, SessionLocal, write_system_log

logger = logging.getLogger("sentinel-m.llm")

# Сильный сигнал — решает формула (без LLM)
SIGNAL_STRONG_BUY = int(os.environ.get("SIGNAL_STRONG_BUY", "55"))
SIGNAL_STRONG_SELL = int(os.environ.get("SIGNAL_STRONG_SELL", "-55"))


def _compute_signal_strength(
    quant_result: dict[str, Any],
    historian_result: dict[str, Any],
) -> tuple[int, int, int]:
    """Returns (signal_strength, quant_final, historian_vector)."""
    trend_boost = 20 if quant_result["trend"] == "UP" else (
        -20 if quant_result["trend"] == "DOWN" else 0
    )
    quant_prob_vector = (quant_result["growth_probability"] - 50) * 2
    quant_final = max(-100, min(100, quant_prob_vector + trend_boost))

    hist_dir_boost = 30 if historian_result["expected_direction"] == "UP" else (
        -30 if historian_result["expected_direction"] == "DOWN" else 0
    )
    historian_vector = int(
        historian_result["match_score"] * historian_result["confidence"]
    ) + hist_dir_boost
    historian_vector = max(-100, min(100, historian_vector))

    signal_strength = int((quant_final * 0.5) + (historian_vector * 0.5))
    return signal_strength, quant_final, historian_vector


def _is_gray_zone(signal_strength: int) -> bool:
    return SIGNAL_STRONG_SELL < signal_strength < SIGNAL_STRONG_BUY


def _code_action_for_signal(signal_strength: int) -> str | None:
    """Сильный сигнал: buy/sell. Серая зона: None (решает Стратег)."""
    if signal_strength >= SIGNAL_STRONG_BUY:
        return "buy"
    if signal_strength <= SIGNAL_STRONG_SELL:
        return "sell"
    return None


def _normalize_strategist_action(raw: str) -> str:
    action = str(raw or "HOLD").strip().upper()
    if action == "BUY":
        return "buy"
    if action == "SELL":
        return "sell"
    return "hold"


# --- 1. СХЕМЫ ДАННЫХ ДЛЯ КАЖДОГО АГЕНТА ---

class QuantDecision(BaseModel):
    trend: Literal["UP", "DOWN", "FLAT"] = Field(..., description="Технический тренд")
    growth_probability: int = Field(..., ge=0, le=100, description="Вероятность роста в процентах")

class HistorianDecision(BaseModel):
    pattern_found: bool = Field(..., description="Найден ли похожий исторический паттерн")
    match_score: int = Field(..., ge=0, le=100, description="Сила совпадения в процентах")
    expected_direction: Literal["UP", "DOWN", "FLAT"] = Field(..., description="Прогноз направления")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Уверенность историка")

class StrategistDecision(BaseModel):
    action: Literal["BUY", "SELL", "HOLD"] = Field(..., description="Итоговое действие")
    reasoning: str = Field(..., description="Обоснование для логов")


# --- 2. УНИВЕРСАЛЬНЫЙ КЛИЕНТ ---

class LLMClient:
    def __init__(self, model: str = "qwen-2.5-72b-instruct"):
        self.api_key = os.getenv("POLZAAI_API_KEY", "pza_ZP7VT0ESuJDLGX8zHq_vA5o6J12rIC5f")
        self.base_url = "https://api.polza.ai/v1"
        self.client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url)
        self.model = model

    async def ask_agent(self, system_prompt: str, user_data: str, pydantic_model: type[BaseModel],
                        max_retries: int = 3) -> dict:
        strict_prompt = f"{system_prompt}\n\nReturn ONLY raw JSON matching the requested schema. No markdown."
        for attempt in range(1, max_retries + 1):
            try:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": strict_prompt},
                        {"role": "user", "content": user_data}
                    ],
                    temperature=0.1,
                    timeout=15.0,
                )
                text = response.choices[0].message.content.strip()
                text = text.replace("```json", "").replace("```", "").strip()

                data = json.loads(text)
                validated = pydantic_model(**data)
                return validated.model_dump()
            except Exception as e:
                logger.error(f"Attempt {attempt} failed: {e}")
                if attempt < max_retries:
                    await asyncio.sleep(2)

        logger.critical("Все попытки исчерпаны.")
        return {"error": "LLM failed"}


# --- 3. ИНТЕГРАЦИЯ С ОРКЕСТРАТОРОМ (DEVOPS) ---

# Эта функция вызывается из главного файла main.py!
# Она принимает свежие данные рынка (market) и истории (rag) от Роли 2.
async def get_llm_decision(market: dict[str, Any], rag: dict[str, Any]) -> dict[str, Any]:
    client = LLMClient()

    # ТВОИ ПОЛНЫЕ ПРОМПТЫ:
    quant_prompt = """Ты Агент-Квант (Quant Agent) в составе автономной торговой системы на бирже.
    Твоя зона ответственности — строгий технический анализ рынка. Ты получаешь на вход текущие рыночные данные: цены, объемы и значения индикаторов.

    ТВОЯ ЗАДАЧА:
    1. Провести математический и технический анализ предоставленных данных.
    2. Определить текущий микро-тренд.
    3. Оценить вероятность дальнейшего роста актива.

    ОГРАНИЧЕНИЯ:
    Ты общаешься с программным интерфейсом. Запрещено использовать любые слова приветствия, рассуждения или markdown-разметку (никаких ```json). Твой ответ должен быть ИСКЛЮЧИТЕЛЬНО сырым объектом JSON.

    ЭТАЛОННЫЙ ФОРМАТ ОТВЕТА:
    {
      "trend": "UP",
      "growth_probability": 65
    }

    ПОЛЯ JSON:
    - "trend": строка. Допустимы ТОЛЬКО значения "UP", "DOWN" или "FLAT".
    - "growth_probability": целое число от 0 до 100, отражающее процентную вероятность роста."""

    historian_prompt = """Ты Агент-Историк (History Agent).
        Ты получаешь выборку из RAG-базы с историческими паттернами, похожими на текущий рынок.

        ТВОЯ ЗАДАЧА:
        1. Оценить исторический паттерн.
        2. Посмотреть, КУДА пошла цена ПОСЛЕ этого паттерна в истории.
        3. Выдать вердикт о вероятном направлении движения.

        ЭТАЛОННЫЙ ФОРМАТ ОТВЕТА:
        {
          "pattern_found": true,
          "match_score": 85,
          "expected_direction": "UP",
          "confidence": 0.8
        }

        ПОЛЯ:
        - "expected_direction": "UP", "DOWN" или "FLAT" (на основе того, что было в истории).
        - "confidence": от 0.0 до 1.0 (насколько ты уверен в повторении истории)."""

    strategist_gray_prompt = f"""Ты Агент-Стратег. Сигнал в СЕРОЙ ЗОНЕ: signal_strength строго между {SIGNAL_STRONG_SELL} и {SIGNAL_STRONG_BUY}.
        При силе >= {SIGNAL_STRONG_BUY} или <= {SIGNAL_STRONG_SELL} решение уже принято автоматически — сюда ты не попадаешь.

        ТВОЯ ЗАДАЧА — принять финальное решение BUY, SELL или HOLD, опираясь на Кванта, Историка и signal_strength.

        Ориентиры (не жёсткие правила):
        - signal_strength > 15 и оба агента бычьи -> чаще BUY
        - signal_strength < -15 и оба медвежьи -> чаще SELL
        - слабый или противоречивый сигнал -> HOLD

        ФОРМАТ (сырой JSON, без markdown):
        {{"action": "BUY"|"SELL"|"HOLD", "reasoning": "кратко на русском"}}"""

    strategist_reasoning_prompt = """Ты Агент-Стратег. Решение action уже принято кодом (сильный сигнал).
        Напиши только краткое обоснование reasoning на русском для логов.
        Верни JSON: {"action": "<то же что decided_action>", "reasoning": "..."}"""

    # ПРЕВРАЩАЕМ РЕАЛЬНЫЕ ДАННЫЕ В ТЕКСТ ДЛЯ НЕЙРОСЕТЕЙ
    ticker = market.get("symbol", "UNKNOWN")
    market_text = f"Актив: {ticker}. Текущая цена: {market.get('price', 0)}. Объем: {market.get('volume', 0)}."
    rag_text = json.dumps(rag, ensure_ascii=False)

    logger.info("Запускаем Кванта и Историка параллельно...")
    quant_task = client.ask_agent(quant_prompt, market_text, QuantDecision)
    historian_task = client.ask_agent(historian_prompt, rag_text, HistorianDecision)
    quant_result, historian_result = await asyncio.gather(quant_task, historian_task)

    # Защита от ошибок нейросети
    if "error" in quant_result or "error" in historian_result:
        logger.warning("Ошибка моделей. Возвращаем HOLD.")
        payload = {"action": "hold", "symbol": ticker, "reasoning": "Ошибка вызова агентов", "confidence": 0.0}
    else:
        logger.info(f"Ответ Кванта: {quant_result}")
        logger.info(f"Ответ Историка: {historian_result}")

        signal_strength, quant_final, historian_vector = _compute_signal_strength(
            quant_result, historian_result
        )
        code_action = _code_action_for_signal(signal_strength)
        in_gray = _is_gray_zone(signal_strength)

        metrics_block = {
            "signal_strength": signal_strength,
            "quant_final": quant_final,
            "historian_vector": historian_vector,
            "zone": "gray" if in_gray else "strong",
            "thresholds": {
                "strong_buy": SIGNAL_STRONG_BUY,
                "strong_sell": SIGNAL_STRONG_SELL,
            },
        }
        strategist_input = json.dumps(
            {
                "quant_analysis": quant_result,
                "historian_analysis": historian_result,
                "calculated_metrics": metrics_block,
            },
            ensure_ascii=False,
        )

        decision_source = "code_strong"
        if in_gray:
            logger.info(
                "Серая зона: strength=%s (между %s и %s) — решает Стратег",
                signal_strength,
                SIGNAL_STRONG_SELL,
                SIGNAL_STRONG_BUY,
            )
            final_decision = await client.ask_agent(
                strategist_gray_prompt, strategist_input, StrategistDecision
            )
            if "error" in final_decision:
                action = "hold"
                decision_source = "gray_fallback_hold"
                reasoning = (
                    f"[Стратег недоступен] signal={signal_strength}, "
                    f"quant={quant_final}, historian={historian_vector}"
                )
            else:
                action = _normalize_strategist_action(final_decision.get("action", "HOLD"))
                decision_source = "strategist_gray"
                reasoning = final_decision.get("reasoning", "")
        else:
            action = code_action or "hold"
            logger.info(
                "Сильный сигнал: strength=%s quant=%s historian=%s -> %s (код)",
                signal_strength,
                quant_final,
                historian_vector,
                action.upper(),
            )
            metrics_block["decided_action"] = action.upper()
            strategist_input = json.dumps(
                {
                    "quant_analysis": quant_result,
                    "historian_analysis": historian_result,
                    "calculated_metrics": metrics_block,
                },
                ensure_ascii=False,
            )
            final_decision = await client.ask_agent(
                strategist_reasoning_prompt, strategist_input, StrategistDecision
            )
            reasoning = final_decision.get("reasoning") or (
                f"Сильный сигнал {signal_strength}: автоматическое решение {action.upper()}"
            )
            if "error" in final_decision:
                reasoning = (
                    f"[reasoning LLM error] Сильный сигнал {signal_strength} -> {action.upper()}"
                )

        payload = {
            "action": action,
            "symbol": ticker,
            "reasoning": reasoning,
            "confidence": round(abs(signal_strength) / 100.0, 2),
            "signal_strength": signal_strength,
            "decision_source": decision_source,
            "zone": metrics_block["zone"],
        }

    # ОБЯЗАТЕЛЬНОЕ ТРЕБОВАНИЕ DEVOPS: Запись в базу данных
    with SessionLocal() as session:
        session.add(
            LLMDecision(
                agent="ai-collegium",
                decision=str(payload["action"]),
                reasoning=str(payload["reasoning"]),
                confidence=float(payload["confidence"]),
            )
        )
        session.commit()

    write_system_log("llm", "LLM decision recorded", payload=json.dumps(payload, ensure_ascii=False))
    src = payload.get("decision_source", "n/a")
    print(
        f"[DEBUG] Решение: {payload['action']} (источник: {src}, "
        f"signal={payload.get('signal_strength')}). {payload['reasoning']}"
    )
    return payload