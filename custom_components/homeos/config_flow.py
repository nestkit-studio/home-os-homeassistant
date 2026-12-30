"""Налаштування через інтерфейс: адреса API і персональний токен HomeOS."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    HomeOSAuthError,
    HomeOSClient,
    HomeOSConnectionError,
    HomeOSError,
    normalize_base_url,
)
from .const import CONF_TOKEN, CONF_URL, DEFAULT_URL, DOMAIN


class HomeOSConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._reauth_entry = None

    async def _validate(self, url: str, token: str) -> tuple[dict | None, str | None]:
        client = HomeOSClient(async_get_clientsession(self.hass), url, token)
        try:
            return await client.self_info(), None
        except HomeOSAuthError:
            return None, "invalid_auth"
        except HomeOSConnectionError:
            return None, "cannot_connect"
        except HomeOSError:
            return None, "unknown"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = normalize_base_url(user_input[CONF_URL])
            token = user_input[CONF_TOKEN].strip()
            info, error = await self._validate(url, token)
            if info:
                # Один токен — один дім; другий запис того ж дому не потрібен.
                await self.async_set_unique_id(info["homeId"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=info.get("homeName") or "HomeOS",
                    data={CONF_URL: url, CONF_TOKEN: token},
                )
            errors["base"] = error or "unknown"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_URL,
                        default=(user_input or {}).get(CONF_URL, DEFAULT_URL),
                    ): str,
                    vol.Required(CONF_TOKEN): str,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._reauth_entry
        if user_input is not None and entry is not None:
            token = user_input[CONF_TOKEN].strip()
            info, error = await self._validate(entry.data[CONF_URL], token)
            if info and info["homeId"] == entry.unique_id:
                return self.async_update_reload_and_abort(
                    entry, data={**entry.data, CONF_TOKEN: token}
                )
            errors["base"] = error or "wrong_home"

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): str}),
            errors=errors,
        )
