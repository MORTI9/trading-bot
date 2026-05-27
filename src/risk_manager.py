import numpy as np
from typing import Tuple, List


class RiskManager:
    def __init__(
            self,
            max_risk_per_trade: float = 0.4,  # Увеличили до 15% для разгона оборота (до 150к на сделку)
            kp: float = 14.0,
            ki: float = 0.05,
            kd: float = 3.5,
            commission_rate: float = 0.0005  # Комиссия из скриншота: 0.05% (0.0005)
    ) -> None:
        self.max_risk_per_trade = max_risk_per_trade
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.commission_rate = commission_rate

        self.integral_error = 0.0
        self.last_error = 0.0

    def calculate_position_size(
            self,
            portfolio_value: float,
            current_drawdown: float,
            ai_confidence: float
    ) -> float:
        ai_confidence = np.clip(ai_confidence, 0.2, 1.0)
        error = max(0.0, current_drawdown)

        # ПИД-вычисления
        p_term = self.kp * error

        self.integral_error = np.clip(self.integral_error + error, 0.0, 1.0)
        i_term = self.ki * self.integral_error

        derivative_error = error - self.last_error
        d_term = self.kd * derivative_error

        pid_output = p_term + i_term + d_term
        self.last_error = error

        decay_multiplier = np.exp(-max(0.0, pid_output))

        base_allocation = portfolio_value * self.max_risk_per_trade * ai_confidence
        final_allocation = base_allocation * decay_multiplier

        absolute_max = portfolio_value * self.max_risk_per_trade
        return float(np.clip(final_allocation, 0.0, absolute_max))

    def calculate_dynamic_stops(
            self,
            current_price: float,
            high_prices: List[float],
            low_prices: List[float],
            close_prices: List[float],
            position_type: str = "long",
            period: int = 14,
            sl_atr_mult: float = 0.4,
            tp_atr_mult: float = 0.7
    ) -> Tuple[float, float]:

        # ЖЕСТКИЕ ПРОЦЕНТЫ: Стоп-лосс 0.8%, Тейк-Профит 1.2%
        sl_percent = 0.008
        tp_percent = 0.012

        sl_dist = current_price * sl_percent
        tp_dist = current_price * tp_percent

        if position_type.lower() == "short":
            stop_loss = current_price + sl_dist
            take_profit = current_price - tp_dist
        else:  # long
            stop_loss = current_price - sl_dist
            take_profit = current_price + tp_dist

        return round(stop_loss, 2), round(take_profit, 2)