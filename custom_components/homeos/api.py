"""Клієнт API HomeOS. Не залежить від Home Assistant: перевіряється окремо (tests/test_api.py)."""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import aiohttp

API_PREFIX = "/api/v1"
TIMEOUT_SECONDS = 15


class HomeOSError(Exception):
    """Будь-яка помилка звернення до HomeOS."""


class HomeOSConnectionError(HomeOSError):
    """Сервер недоступний або не відповів вчасно."""


class HomeOSAuthError(HomeOSError):
    """Токен невідомий, відкликаний або прострочений (401)."""


class HomeOSForbiddenError(HomeOSError):
    """Токену бракує права для цієї дії або роль у домі не дозволяє її (403)."""


class HomeOSNotFoundError(HomeOSError):
    """Ресурсу немає, або він в іншому домі (404)."""


class HomeOSRequestError(HomeOSError):
    """Сервер відхилив запит (400, 409, 5xx…); у повідомленні — його пояснення."""


def normalize_base_url(url: str) -> str:
    """`https://host`, `https://host/` і `https://host/api/v1` → `https://host/api/v1`."""
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    if not url.endswith(API_PREFIX):
        url += API_PREFIX
    return url


def _drop_none(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


def _items(payload: Any) -> list[dict[str, Any]]:
    """Списки HomeOS приходять як `{items, total, …}`; пряму масив теж приймаємо."""
    if isinstance(payload, dict):
        payload = payload.get("items", [])
    return payload if isinstance(payload, list) else []


class HomeOSClient:
    """Токен прив'язаний до одного дому, тож id дому береться з нього (`self_info`)."""

    def __init__(
        self, session: aiohttp.ClientSession, base_url: str, token: str
    ) -> None:
        self._session = session
        self._base = normalize_base_url(base_url)
        self._token = token.strip()
        self._home_id: Optional[str] = None

    @property
    def home_id(self) -> Optional[str]:
        return self._home_id

    async def _request(
        self, method: str, path: str, json: Optional[dict] = None, params: Optional[dict] = None
    ) -> Any:
        try:
            async with self._session.request(
                method,
                f"{self._base}{path}",
                json=json,
                params=params,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECONDS),
            ) as response:
                if response.status == 204:
                    return None
                try:
                    body = await response.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError):
                    body = None
                if response.status < 400:
                    return body
                message = _error_message(body) or f"HTTP {response.status}"
                if response.status == 401:
                    raise HomeOSAuthError(message)
                if response.status == 403:
                    raise HomeOSForbiddenError(message)
                if response.status == 404:
                    raise HomeOSNotFoundError(message)
                raise HomeOSRequestError(message)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HomeOSConnectionError(str(err) or "No response") from err

    async def self_info(self) -> dict[str, Any]:
        """Перевіряє токен: `{homeId, homeName, scopes, user}`."""
        info = await self._request("GET", "/api-token/self")
        self._home_id = info["homeId"]
        return info

    async def _home(self) -> str:
        if self._home_id is None:
            await self.self_info()
        assert self._home_id is not None
        return self._home_id

    async def create_task(
        self,
        title: str,
        description: Optional[str] = None,
        due_date: Optional[str] = None,
        priority: Optional[str] = None,
    ) -> dict[str, Any]:
        home = await self._home()
        return await self._request(
            "POST",
            f"/homes/{home}/tasks",
            json=_drop_none(
                {
                    "title": title,
                    "description": description,
                    "dueDate": due_date,
                    "priority": priority,
                }
            ),
        )

    async def add_expense(
        self,
        title: str,
        amount: float,
        kind: Optional[str] = None,
        currency: Optional[str] = None,
        date: Optional[str] = None,
    ) -> dict[str, Any]:
        home = await self._home()
        return await self._request(
            "POST",
            f"/homes/{home}/expenses",
            json=_drop_none(
                {
                    "title": title,
                    "amount": amount,
                    "kind": kind,
                    "currency": currency,
                    "date": date,
                }
            ),
        )

    async def list_maintenance(self) -> list[dict[str, Any]]:
        home = await self._home()
        return _items(
            await self._request(
                "GET", f"/homes/{home}/maintenance", params={"limit": 100}
            )
        )

    async def complete_maintenance(
        self, maintenance_id: str, performed_at: Optional[str] = None
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/maintenance/{maintenance_id}/complete",
            json=_drop_none({"performedAt": performed_at}),
        )

    async def list_shopping_lists(self) -> list[dict[str, Any]]:
        home = await self._home()
        return _items(
            await self._request(
                "GET", f"/homes/{home}/shopping-lists", params={"limit": 100}
            )
        )

    async def add_shopping_item(
        self, list_id: str, title: str, quantity: Optional[str] = None
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/shopping-lists/{list_id}/items",
            json=_drop_none({"title": title, "quantity": quantity}),
        )


def _error_message(body: Any) -> Optional[str]:
    """NestJS віддає `{message: str | [str]}`; беремо людський текст."""
    if not isinstance(body, dict):
        return None
    message = body.get("message")
    if isinstance(message, list):
        return "; ".join(str(m) for m in message)
    return str(message) if message else None
