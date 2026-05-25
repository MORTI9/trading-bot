"""
Списки тикеров для конвейера Sentinel-M.

WATCHLIST_MODE=dev  — урезанный список (по умолчанию, для отладки и ArenaGo)
WATCHLIST_MODE=full — полный список из 20 бумаг
"""

from __future__ import annotations

import os

# Полный watchlist (не удалять — для продакшн-режима)
FULL_WATCHLIST: list[str] = [
    "LKOH", "SBER", "ROSN", "GAZP", "VTBR", "YDEX", "PLZL", "T", "NVTK",
    "X5", "GMKN", "MGNT", "ALRS", "AFLT", "CHMF", "NLMK", "MOEX", "SNGSP",
    "MTSS", "PIKK",
]

# Урезанный watchlist для отладки (1–3 ликвидные бумаги)
DEV_WATCHLIST: list[str] = ["SBER", "LKOH", "GAZP"]

# Обратная совместимость с кодом, где импортировали TARGET_WATCHLIST
TARGET_WATCHLIST = FULL_WATCHLIST


def get_active_watchlist() -> list[str]:
    mode = os.environ.get("WATCHLIST_MODE", "dev").strip().lower()
    if mode == "full":
        return list(FULL_WATCHLIST)
    return list(DEV_WATCHLIST)
