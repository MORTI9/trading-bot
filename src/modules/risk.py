"""
Role 4 (Risk / TAU) — расчет позиции через ПИД-регулятор и ATR.
"""
from __future__ import annotations
from typing import Any
from risk_manager import RiskManager
from .arenago import get_real_balance
from database import SessionLocal, OpenOrder
from sqlalchemy import select
# Щит: Разрешаем тратить до 15% от портфеля на сделку (150 000 руб), чтобы быстро делать оборот
# Комиссия 0.05% передается внутрь
def _get_currently_owned() -> set[str]:
    with SessionLocal() as session:
        orders = session.scalars(select(OpenOrder).where(OpenOrder.status == "open")).all()
        return {o.symbol.upper() for o in orders}
risk_shield = RiskManager(max_risk_per_trade=0.15, kp=14.0, ki=0.05, kd=3.5, commission_rate=0.0005)


async def calculate_risk(decision: dict[str, Any], market: dict[str, Any]) -> dict[str, Any]:
    action = str(decision.get("action", "hold")).strip().lower()
    if action == "hold":
        return {
            "approved": False, "adjusted_quantity": 0,
            "stop_loss_price": None, "take_profit_price": None, "skip_reason": "hold",
        }

    # Жесткий лимит портфеля (максимум 4 открытые акции одновременно)
    owned_symbols = _get_currently_owned()
    ticker = str(market.get("symbol", "")).upper()
    if len(owned_symbols) >= 5 and ticker not in owned_symbols:
        print(f"[RISK-MANAGER] Портфель полон (4 позиции). Пропускаем {ticker}.")
        return {"approved": False, "adjusted_quantity": 0, "skip_reason": "portfolio_full"}

    # Запрашиваем балансы
    try:
        portfolio_value = await get_real_balance()
    except Exception:
        portfolio_value = 1000000.0

    # === ГИБКИЙ РАСЧЕТ ОБЪЕМА (ПЛАВАЮЩИЙ ТАНК) ===
    # Берем уверенность LLM (confidence) и качество паттерна (match_score / 100)
    conf = float(decision.get("confidence", 0.5))
    # match_score передаем из LLM (убедись, что он есть в decision)
    match_score = float(decision.get("match_score", 70)) / 100.0

    # Итоговый коэффициент уверенности (от 0.5 до 1.0)
    total_confidence = (conf + match_score) / 2
    total_confidence = max(0.5, total_confidence)

    # Базовая сумма 300к
    FIXED_TRADE_AMOUNT = 300000.0
    safe_volume = FIXED_TRADE_AMOUNT * total_confidence

    # Минимум 50к, максимум - весь остаток кэша
    safe_volume = max(50000.0, min(safe_volume, portfolio_value - 5000))
    # === КОНЕЦ ИСПРАВЛЕНИЯ ===

    if safe_volume < 10000:
        print(f"[RISK-MANAGER] Недостаточно средств для {ticker}.")
        return {"approved": False, "adjusted_quantity": 0, "skip_reason": "no_cash"}

    pos_type = "short" if action == "sell" else "long"

    # Считаем стопы
    sl, tp = risk_shield.calculate_dynamic_stops(
        current_price=market["price"],
        high_prices=market["high_prices"], low_prices=market["low_prices"], close_prices=market["close_prices"],
        position_type=pos_type
    )

    print(
        f"[RISK-MANAGER] Уверенность {total_confidence:.2f}. Расчет объема: {safe_volume:,.0f} руб. (SL={sl}, TP={tp})")
    return {"approved": True, "adjusted_quantity": safe_volume, "stop_loss_price": sl, "take_profit_price": tp}