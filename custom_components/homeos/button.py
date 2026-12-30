"""Кнопки «Виконано» для кожного пункту обслуговування дому."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import HomeOSError
from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()

    @callback
    def add_new() -> None:
        fresh = [
            HomeOSMaintenanceButton(coordinator, entry, item)
            for item in coordinator.data or []
            if item["id"] not in known
        ]
        known.update(b.maintenance_id for b in fresh)
        if fresh:
            async_add_entities(fresh)

    add_new()
    # З'явилося нове обслуговування в HomeOS — з'являється й кнопка.
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class HomeOSMaintenanceButton(CoordinatorEntity, ButtonEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:wrench-check"

    def __init__(self, coordinator, entry: ConfigEntry, item: dict) -> None:
        super().__init__(coordinator)
        self.maintenance_id: str = item["id"]
        self._title: str = item.get("title", "")
        thing = (item.get("thing") or {}).get("name")
        self._attr_name = f"{self._title} · {thing}" if thing else self._title
        self._attr_unique_id = f"{entry.entry_id}_maintenance_{self.maintenance_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"HomeOS · {coordinator.home_name}",
            manufacturer="HomeOS",
            entry_type=None,
        )

    @property
    def available(self) -> bool:
        return super().available and any(
            i["id"] == self.maintenance_id for i in self.coordinator.data or []
        )

    @property
    def extra_state_attributes(self) -> dict:
        item = next(
            (i for i in self.coordinator.data or [] if i["id"] == self.maintenance_id),
            {},
        )
        return {
            "maintenance_id": self.maintenance_id,
            "next_due_at": item.get("nextDueAt"),
            "last_performed_at": item.get("lastPerformedAt"),
        }

    async def async_press(self) -> None:
        try:
            await self.coordinator.client.complete_maintenance(self.maintenance_id)
        except HomeOSError as err:
            raise HomeAssistantError(f"HomeOS error: {err}") from err
        await self.coordinator.async_request_refresh()
