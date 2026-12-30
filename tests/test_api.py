"""Перевірка клієнта API проти фальшивого сервера HomeOS. Без Home Assistant."""
import asyncio
import importlib.util
import pathlib

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

_spec = importlib.util.spec_from_file_location(
    "homeos_api",
    pathlib.Path(__file__).parent.parent / "custom_components" / "homeos" / "api.py",
)
api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(api)

TOKEN = "hos_test-token"
HOME = "11111111-1111-7111-8111-111111111111"


def run(coro):
    return asyncio.run(coro)


class Fake:
    """Запам'ятовує останній запит і віддає заготовлені відповіді."""

    def __init__(self):
        self.calls = []
        self.replies = {}

    async def handle(self, request: web.Request):
        body = await request.json() if request.can_read_body else None
        self.calls.append(
            (request.method, request.path, body, request.headers.get("Authorization"))
        )
        status, payload = self.replies.get(
            (request.method, request.path), (200, {})
        )
        if status == 204:
            return web.Response(status=204)
        return web.json_response(payload, status=status)


async def with_client(fake, fn):
    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", fake.handle)
    server = TestServer(app)
    await server.start_server()
    try:
        async with aiohttp.ClientSession() as session:
            client = api.HomeOSClient(session, str(server.make_url("/")), TOKEN)
            return await fn(client)
    finally:
        await server.close()


def test_normalize_base_url():
    f = api.normalize_base_url
    assert f("https://api.home-os.pp.ua") == "https://api.home-os.pp.ua/api/v1"
    assert f("https://api.home-os.pp.ua/") == "https://api.home-os.pp.ua/api/v1"
    assert f("https://api.home-os.pp.ua/api/v1/") == "https://api.home-os.pp.ua/api/v1"
    assert f("api.home-os.pp.ua") == "https://api.home-os.pp.ua/api/v1"
    assert f("http://192.168.1.5:3000") == "http://192.168.1.5:3000/api/v1"


def test_self_info_remembers_the_home_and_sends_the_token():
    fake = Fake()
    fake.replies[("GET", "/api/v1/api-token/self")] = (
        200,
        {"homeId": HOME, "homeName": "Квартира", "scopes": ["read"]},
    )

    async def go(client):
        info = await client.self_info()
        assert info["homeName"] == "Квартира"
        assert client.home_id == HOME

    run(with_client(fake, go))
    assert fake.calls[0][3] == f"Bearer {TOKEN}"


def test_create_task_sends_only_given_fields():
    fake = Fake()
    fake.replies[("GET", "/api/v1/api-token/self")] = (200, {"homeId": HOME})
    fake.replies[("POST", f"/api/v1/homes/{HOME}/tasks")] = (201, {"id": "t1"})

    async def go(client):
        await client.create_task("Помити вікна", due_date="2027-01-05", priority="high")

    run(with_client(fake, go))
    method, path, body, _ = fake.calls[-1]
    assert (method, path) == ("POST", f"/api/v1/homes/{HOME}/tasks")
    assert body == {"title": "Помити вікна", "dueDate": "2027-01-05", "priority": "high"}


def test_add_expense_maps_fields():
    fake = Fake()
    fake.replies[("GET", "/api/v1/api-token/self")] = (200, {"homeId": HOME})

    async def go(client):
        await client.add_expense("Світло", 120.5, kind="expense", currency="UAH")

    run(with_client(fake, go))
    assert fake.calls[-1][2] == {
        "title": "Світло",
        "amount": 120.5,
        "kind": "expense",
        "currency": "UAH",
    }


def test_lists_accept_paginated_and_plain_responses():
    fake = Fake()
    fake.replies[("GET", "/api/v1/api-token/self")] = (200, {"homeId": HOME})
    fake.replies[("GET", f"/api/v1/homes/{HOME}/maintenance")] = (
        200,
        {"items": [{"id": "m1", "title": "Фільтр"}], "total": 1},
    )
    fake.replies[("GET", f"/api/v1/homes/{HOME}/shopping-lists")] = (
        200,
        [{"id": "l1", "title": "Продукти"}],
    )

    async def go(client):
        assert [m["id"] for m in await client.list_maintenance()] == ["m1"]
        assert [l["id"] for l in await client.list_shopping_lists()] == ["l1"]

    run(with_client(fake, go))


def test_complete_maintenance_and_shopping_item():
    fake = Fake()

    async def go(client):
        await client.complete_maintenance("m1", performed_at="2027-01-02")
        await client.complete_maintenance("m2")
        await client.add_shopping_item("l1", "Молоко", "2 л")

    run(with_client(fake, go))
    assert fake.calls[0][1:3] == ("/api/v1/maintenance/m1/complete", {"performedAt": "2027-01-02"})
    assert fake.calls[1][2] == {}
    assert fake.calls[2][1:3] == ("/api/v1/shopping-lists/l1/items", {"title": "Молоко", "quantity": "2 л"})


@pytest.mark.parametrize(
    "status,exc",
    [
        (401, "HomeOSAuthError"),
        (403, "HomeOSForbiddenError"),
        (404, "HomeOSNotFoundError"),
        (400, "HomeOSRequestError"),
        (500, "HomeOSRequestError"),
    ],
)
def test_http_errors_map_to_exceptions_with_the_server_message(status, exc):
    fake = Fake()
    fake.replies[("GET", "/api/v1/api-token/self")] = (
        status,
        {"message": ["title must be shorter", "amount must be positive"]},
    )

    async def go(client):
        with pytest.raises(getattr(api, exc)) as caught:
            await client.self_info()
        assert "title must be shorter; amount must be positive" in str(caught.value)

    run(with_client(fake, go))


def test_unreachable_server_is_a_connection_error():
    async def go():
        async with aiohttp.ClientSession() as session:
            client = api.HomeOSClient(session, "http://127.0.0.1:9", TOKEN)
            with pytest.raises(api.HomeOSConnectionError):
                await client.self_info()

    run(go())
