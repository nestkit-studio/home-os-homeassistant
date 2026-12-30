"""Інтеграція HomeOS: дії з Home Assistant у вашому домі HomeOS."""
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    HomeOSAuthError,
    HomeOSClient,
    HomeOSConnectionError,
    HomeOSError,
    HomeOSForbiddenError,
)
from .const import (
    CONF_TOKEN,
    CONF_URL,
    DOMAIN,
    SERVICE_ADD_EXPENSE,
    SERVICE_ADD_SHOPPING_ITEM,
    SERVICE_COMPLETE_MAINTENANCE,
    SERVICE_CREATE_TASK,
    UPDATE_INTERVAL_MINUTES,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["button"]

ENTRY_ID = "config_entry_id"
_TARGET = {vol.Optional(ENTRY_ID): cv.string}

CREATE_TASK_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required("title"): cv.string,
        vol.Optional("description"): cv.string,
        vol.Optional("due_date"): cv.date,
        vol.Optional("priority"): vol.In(["low", "medium", "high", "urgent"]),
    }
)
ADD_EXPENSE_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required("title"): cv.string,
        vol.Required("amount"): vol.All(vol.Coerce(float), vol.Range(min=0.01)),
        vol.Optional("kind"): vol.In(["expense", "income"]),
        vol.Optional("currency"): vol.All(cv.string, vol.Length(min=3, max=3)),
        vol.Optional("date"): cv.date,
    }
)
ADD_SHOPPING_ITEM_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required("title"): cv.string,
        vol.Optional("quantity"): cv.string,
        vol.Optional("list_name"): cv.string,
        vol.Optional("list_id"): cv.string,
    }
)
COMPLETE_MAINTENANCE_SCHEMA = vol.Schema(
    {
        **_TARGET,
        vol.Required("maintenance_id"): cv.string,
        vol.Optional("performed_at"): cv.date,
    }
)


class HomeOSCoordinator(DataUpdateCoordinator[list[dict[str, Any]]]):
    """Перелік обслуговування дому (для кнопок «Виконано»)."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: HomeOSClient
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )
        self.client = client
        self.entry = entry
        self.home_name: str = entry.title

    async def _async_update_data(self) -> list[dict[str, Any]]:
        try:
            return await self.client.list_maintenance()
        except HomeOSAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HomeOSForbiddenError:
            # Токен без права «read»: дії-сервіси працюють, а кнопок не буде.
            return []
        except HomeOSConnectionError as err:
            raise UpdateFailed(str(err)) from err
        except HomeOSError as err:
            raise UpdateFailed(str(err)) from err


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = HomeOSClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN]
    )
    try:
        await client.self_info()
    except HomeOSAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except HomeOSError as err:
        from homeassistant.exceptions import ConfigEntryNotReady

        raise ConfigEntryNotReady(str(err)) from err

    coordinator = HomeOSCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    if not hass.services.has_service(DOMAIN, SERVICE_CREATE_TASK):
        _register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            for service in (
                SERVICE_CREATE_TASK,
                SERVICE_ADD_EXPENSE,
                SERVICE_ADD_SHOPPING_ITEM,
                SERVICE_COMPLETE_MAINTENANCE,
            ):
                hass.services.async_remove(DOMAIN, service)
    return unloaded


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> HomeOSCoordinator:
    """Запис інтеграції для виклику: за `config_entry_id`, а якщо дім один — він."""
    entries: dict[str, HomeOSCoordinator] = hass.data.get(DOMAIN, {})
    entry_id = call.data.get(ENTRY_ID)
    if entry_id:
        if entry_id not in entries:
            raise HomeAssistantError(f"Unknown HomeOS entry: {entry_id}")
        return entries[entry_id]
    if len(entries) == 1:
        return next(iter(entries.values()))
    raise HomeAssistantError(
        "Several HomeOS homes are connected: pass config_entry_id"
    )


async def _call_api(coro) -> Any:
    """Помилки HomeOS → зрозумілі помилки Home Assistant (їх бачить автоматизація)."""
    try:
        return await coro
    except HomeOSForbiddenError as err:
        raise HomeAssistantError(f"HomeOS refused: {err}") from err
    except HomeOSError as err:
        raise HomeAssistantError(f"HomeOS error: {err}") from err


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _register_services(hass: HomeAssistant) -> None:
    async def create_task(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        await _call_api(
            c.client.create_task(
                call.data["title"],
                description=call.data.get("description"),
                due_date=_iso(call.data.get("due_date")),
                priority=call.data.get("priority"),
            )
        )

    async def add_expense(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        await _call_api(
            c.client.add_expense(
                call.data["title"],
                call.data["amount"],
                kind=call.data.get("kind"),
                currency=(call.data.get("currency") or "").upper() or None,
                date=_iso(call.data.get("date")),
            )
        )

    async def add_shopping_item(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        list_id = call.data.get("list_id")
        if not list_id:
            lists = await _call_api(c.client.list_shopping_lists())
            list_id = _pick_list(lists, call.data.get("list_name"))
        await _call_api(
            c.client.add_shopping_item(
                list_id, call.data["title"], call.data.get("quantity")
            )
        )

    async def complete_maintenance(call: ServiceCall) -> None:
        c = _coordinator(hass, call)
        await _call_api(
            c.client.complete_maintenance(
                call.data["maintenance_id"], _iso(call.data.get("performed_at"))
            )
        )
        await c.async_request_refresh()

    hass.services.async_register(
        DOMAIN, SERVICE_CREATE_TASK, create_task, schema=CREATE_TASK_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SERVICE_ADD_EXPENSE, add_expense, schema=ADD_EXPENSE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_SHOPPING_ITEM,
        add_shopping_item,
        schema=ADD_SHOPPING_ITEM_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_COMPLETE_MAINTENANCE,
        complete_maintenance,
        schema=COMPLETE_MAINTENANCE_SCHEMA,
    )


def _pick_list(lists: list[dict[str, Any]], name: str | None) -> str:
    """Який список покупок: за назвою; без назви — єдиний, що є."""
    if name:
        wanted = name.strip().casefold()
        for item in lists:
            if str(item.get("title", "")).strip().casefold() == wanted:
                return item["id"]
        raise HomeAssistantError(f'Shopping list "{name}" not found')
    if len(lists) == 1:
        return lists[0]["id"]
    if not lists:
        raise HomeAssistantError("There are no shopping lists in this home")
    raise HomeAssistantError("Several shopping lists exist: pass list_name or list_id")
