import numpy as np
from typing import Tuple, List, Union

class RiskManager:
    def __init__(
        self, 
        max_risk_per_trade: float = 0.05, 
        kp: float = 14.0,                  # Подогнали под срез объема вдвое при 5% просадки
        ki: float = 0.05,                 
        kd: float = 3.5                   
    ) -> None:
        self.max_risk_per_trade = max_risk_per_trade
        self.kp = kp
        self.ki = ki
        self.kd = kd
        
        self.integral_error = 0.0
        self.last_error = 0.0

    def calculate_position_size(
        self, 
        portfolio_value: float, 
        current_drawdown: float, 
        ai_confidence: float
    ) -> float:
        ai_confidence = np.clip(ai_confidence, 0.0, 1.0)
        error = max(0.0, current_drawdown)
        
        # ПИД-вычисления
        p_term = self.kp * error
        
        # Anti-windup (ограничиваем память интеграла, чтобы регулятор не застревал в блоке)
        self.integral_error = np.clip(self.integral_error + error, 0.0, 1.0)
        i_term = self.ki * self.integral_error
        
        derivative_error = error - self.last_error
        d_term = self.kd * derivative_error
        
        pid_output = p_term + i_term + d_term
        self.last_error = error
        
        # Экспоненциальный фильтр ТАУ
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
        period: int = 14,
        sl_atr_mult: float = 1.5,
        tp_atr_mult: float = 3.0
    ) -> Tuple[float, float]:
        high = np.asarray(high_prices)
        low = np.asarray(low_prices)
        close = np.asarray(close_prices)
        
        close_prev = close[:-1]
        high_curr = high[1:]
        low_curr = low[1:]
        
        tr1 = high_curr - low_curr
        tr2 = np.abs(high_curr - close_prev)
        tr3 = np.abs(low_curr - close_prev)
        
        tr = np.maximum(tr1, np.maximum(tr2, tr3))
        atr = float(np.mean(tr[-period:]))
        
        stop_loss = current_price - (sl_atr_mult * atr)
        take_profit = current_price + (tp_atr_mult * atr)
        
        return round(stop_loss, 2), round(take_profit, 2)
