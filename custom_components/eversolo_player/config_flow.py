"""Config flow for the Eversolo Player integration (HTTP REST)."""

import json
import logging
from typing import Any

import aiohttp
import probatio as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult

from .const import CONF_HOST, CONF_PORT, DEFAULT_PORT, DOMAIN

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

            ok = await self._async_test_connection(host, port)
            if not ok:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()

                title = await self._async_get_device_title(host, port)
                return self.async_create_entry(
                    title=title or f"Eversolo ({host})",
                    data={CONF_HOST: host, CONF_PORT: port},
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
