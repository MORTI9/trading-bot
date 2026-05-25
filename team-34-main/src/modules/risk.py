"""
Role 4 (Risk / TAU) — расчет позиции через ПИД-регулятор и ATR.
"""
from __future__ import annotations
from typing import Any
from risk_manager import RiskManager # Импортируем готовый модуль 4-го разработчика

# Инициализируем Щит (коэффициенты уже подобраны 4-м разрабом)
risk_shield = RiskManager(max_risk_per_trade=0.05, kp=14.0, ki=0.05, kd=3.5)


async def calculate_risk(decision: dict[str, Any], market: dict[str, Any]) -> dict[str, Any]:
    action = str(decision.get("action", "hold")).strip().lower()
    if action == "hold":
        print("[RISK-MANAGER] HOLD — расчёт объёма и стопов пропущен")
        return {
            "approved": False,
            "adjusted_quantity": 0,
            "stop_loss_price": None,
            "take_profit_price": None,
            "skip_reason": "hold",
        }

    portfolio_value = 100000.0
    current_drawdown = 0.07

    # 1. Считаем безопасный объем
    safe_volume = risk_shield.calculate_position_size(
        portfolio_value, current_drawdown, decision.get("confidence", 0.5)
    )

    # 2. Считаем Стопы по ATR
    sl, tp = risk_shield.calculate_dynamic_stops(
        market["price"], market["high_prices"], market["low_prices"], market["close_prices"]
    )

    # --- ДОБАВЬ ЭТУ СТРОКУ, ЧТОБЫ ВИДЕТЬ РЕЗУЛЬТАТЫ ---
    print(f"[RISK-MANAGER] Расчет готов: Объем=${safe_volume:,.2f}, SL={sl}, TP={tp}")

    return {
        "approved": True,
        "adjusted_quantity": safe_volume,
        "stop_loss_price": sl,
        "take_profit_price": tp
    }