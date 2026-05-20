"""Pipeline modules — each teammate owns one file (mock until integrated)."""

from modules.arenago import execute_order, on_startup
from modules.llm import get_llm_decision
from modules.market import get_market_data
from modules.rag import get_rag_context
from modules.risk import calculate_risk

__all__ = [
    "get_market_data",
    "get_rag_context",
    "get_llm_decision",
    "calculate_risk",
    "execute_order",
    "on_startup",
]
