"""Config flow for the Eversolo Player integration (HTTP REST)."""

import json
import logging
from typing import Any

import aiohttp
import probatio as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult

from .const import CONF_HOST, CONF_MAC, CONF_PORT, DEFAULT_PORT, DOMAIN
from .wol import normalize_mac

_LOGGER = logging.getLogger(__name__)


class EversoloPlayerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Eversolo player."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Entry step: show manual config form."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input.get(CONF_PORT, DEFAULT_PORT)
            mac: str | None = None
            raw_mac = str(user_input.get(CONF_MAC, "") or "").strip()
            if raw_mac:
                try:
                    mac = normalize_mac(raw_mac)
                except ValueError:
                    errors["base"] = "invalid_mac"

            ok = False
            if not errors:
                ok = await self._async_test_connection(host, port)
                if not ok and not mac:
                    errors["base"] = "cannot_connect"
            if not errors:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()

                title = await self._async_get_device_title(host, port) if ok else ""
                data: dict[str, Any] = {CONF_HOST: host, CONF_PORT: port}
                if mac:
                    data[CONF_MAC] = mac
                return self.async_create_entry(
                    title=title or f"Eversolo ({host})",
                    data=data,
                )

        previous = user_input or {}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_HOST, default=previous.get(CONF_HOST, "")
                    ): str,
                    vol.Required(
                        CONF_PORT, default=previous.get(CONF_PORT, DEFAULT_PORT)
                    ): int,
                    vol.Optional(
                        CONF_MAC, default=previous.get(CONF_MAC, "")
                    ): str,
                }
            ),
            errors=errors,
        )

    async def _async_test_connection(self, host: str, port: int) -> bool:
        """Probe by fetching getState."""
        url = f"http://{host}:{port}/MusicControl/v2/getState"
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp,
            ):
                return resp.status == 200
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            _LOGGER.debug("Probe failed %s: %s", url, err)
            return False

    async def _async_get_device_title(self, host: str, port: int) -> str:
        """Fetch device model from getState.deviceInfo."""
        url = f"http://{host}:{port}/MusicControl/v2/getState"
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp,
            ):
                if resp.status != 200:
                    return ""
                data = json.loads(await resp.text())
                info = data.get("deviceInfo", {})
                return info.get("deviceName", "") or info.get("model", "")
        except (aiohttp.ClientError, json.JSONDecodeError, TimeoutError):
            return ""
