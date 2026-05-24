"""
Async HTTP client for ArenaGo trading API (https://arenago.ru/api).
"""

from __future__ import annotations

import os
from typing import Any

import aiohttp

DEFAULT_BASE_URL = "https://arenago.ru"
DEFAULT_TIMEOUT_SEC = 30.0


class ArenaGoClient:
    """Thin async wrapper around ArenaGo REST endpoints."""

    def __init__(
        self,
        *,
        api_token: str | None = None,
        bot_name: str | None = None,
        base_url: str | None = None,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self.api_token = api_token or os.environ.get("ARENAGO_API_TOKEN", "").strip()
        self.bot_name = bot_name or os.environ.get("ARENAGO_BOT_NAME", "Sentinel-M")
        self.base_url = (base_url or os.environ.get("ARENAGO_BASE_URL", DEFAULT_BASE_URL)).rstrip(
            "/"
        )
        self.timeout_sec = timeout_sec

    @property
    def configured(self) -> bool:
        return bool(self.api_token)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": self.api_token,
            "Content-Type": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        url = f"{self.base_url}{path}"
        timeout = aiohttp.ClientTimeout(total=self.timeout_sec)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.request(
                method,
                url,
                headers=self._headers(),
                json=json_body,
            ) as response:
                status = response.status
                try:
                    body = await response.json()
                except aiohttp.ContentTypeError:
                    text = await response.text()
                    body = {"error": text or f"HTTP {status}"}
                return status, body

    async def submit_order(
        self,
        *,
        secid: str,
        direction: str,
        quantity: int,
    ) -> dict[str, Any]:
        """
        Place a market order.

        direction: 'B' (buy) or 'S' (sell)
        """
        payload = {
            "direction": direction,
            "secid": secid,
            "quantity": quantity,
            "bot": self.bot_name,
        }
        status, body = await self._request("POST", "/api/submit_order", json_body=payload)
        if status >= 400 or body.get("error"):
            return {
                "success": False,
                "http_status": status,
                "error": body.get("error") or body,
                "request": payload,
            }
        if isinstance(body, dict):
            body.setdefault("success", True)
            return body
        return {"success": False, "error": body, "request": payload}

    async def get_positions(self) -> list[dict[str, Any]]:
        status, body = await self._request(
            "GET", f"/api/positions/{self.bot_name}"
        )
        if status >= 400:
            raise ArenaGoAPIError(f"positions HTTP {status}: {body}")
        if isinstance(body, list):
            return body
        if isinstance(body, dict) and "error" in body:
            raise ArenaGoAPIError(str(body["error"]))
        return []

    async def get_trades(self) -> list[dict[str, Any]]:
        status, body = await self._request("GET", f"/api/trades/{self.bot_name}")
        if status >= 400:
            raise ArenaGoAPIError(f"trades HTTP {status}: {body}")
        if isinstance(body, list):
            return body
        if isinstance(body, dict) and "error" in body:
            raise ArenaGoAPIError(str(body["error"]))
        return []

    async def get_bots(self) -> list[dict[str, Any]]:
        status, body = await self._request("GET", "/api/bots")
        if status >= 400:
            raise ArenaGoAPIError(f"bots HTTP {status}: {body}")
        if isinstance(body, list):
            return body
        return []


class ArenaGoAPIError(Exception):
    """Raised when ArenaGo returns an unexpected or fatal API error."""
