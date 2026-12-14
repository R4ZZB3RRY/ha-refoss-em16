"""Config flow for the Refoss EM16 HTTP integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .client import EM16Client
from .const import (
    CONF_FIRMWARE,
    CONF_HOST,
    CONF_HW_VERSION,
    CONF_MAC,
    CONF_MODEL,
    CONF_NAME,
    CONF_SCAN_INTERVAL,
    CONF_UUID,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TITLE,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    MODEL,
    parse_scan_interval,
)
from .errors import EM16ConnectionError, EM16ResponseError
from .protocol import SystemInfo, is_em16, normalize_host

_LOGGER = logging.getLogger(__name__)


def _scan_selector() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=MIN_SCAN_INTERVAL,
            max=MAX_SCAN_INTERVAL,
            step=1,
            mode=NumberSelectorMode.BOX,
            unit_of_measurement="s",
        )
    )


def _user_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST): TextSelector(),
            vol.Optional(CONF_NAME, default=""): TextSelector(),
            vol.Required(
                CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL
            ): _scan_selector(),
        }
    )


class RefossEM16ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up an EM16 from its IP address."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the host and confirm the device with System.All."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, result = await self._async_create_from_user(user_input)
            if result is not None:
                return result

        schema = _user_schema()
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Update the host after the device changes address."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                host = normalize_host(user_input[CONF_HOST])
            except (KeyError, ValueError):
                errors[CONF_HOST] = "invalid_host"
            else:
                try:
                    info = await self._async_probe(host)
                except EM16ConnectionError as err:
                    self._log_probe_failure(host, err)
                    errors["base"] = "cannot_connect"
                except EM16ResponseError as err:
                    self._log_probe_failure(host, err)
                    errors["base"] = "invalid_response"
                else:
                    if not is_em16(info):
                        errors["base"] = "not_em16"
                    else:
                        expected = entry.unique_id or entry.data.get(CONF_UUID)
                        if info.uuid != expected:
                            errors["base"] = "wrong_device"
                        else:
                            return self.async_update_reload_and_abort(
                                entry,
                                data_updates=_identity_updates(host, info),
                                reload_even_if_entry_is_unchanged=False,
                            )

        schema = self.add_suggested_values_to_schema(
            vol.Schema({vol.Required(CONF_HOST): TextSelector()}),
            user_input or {CONF_HOST: entry.data.get(CONF_HOST, "")},
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
            description_placeholders={"name": entry.title},
        )

    async def _async_create_from_user(
        self, user_input: dict[str, Any]
    ) -> tuple[dict[str, str], ConfigFlowResult | None]:
        errors: dict[str, str] = {}
        try:
            host = normalize_host(user_input[CONF_HOST])
        except (KeyError, ValueError):
            return {CONF_HOST: "invalid_host"}, None
        try:
            scan = parse_scan_interval(user_input[CONF_SCAN_INTERVAL])
        except (KeyError, ValueError):
            return {CONF_SCAN_INTERVAL: "invalid_scan_interval"}, None

        try:
            info = await self._async_probe(host)
        except EM16ConnectionError as err:
            self._log_probe_failure(host, err)
            errors["base"] = "cannot_connect"
        except EM16ResponseError as err:
            self._log_probe_failure(host, err)
            errors["base"] = "invalid_response"
        else:
            if not is_em16(info):
                errors["base"] = "not_em16"
            else:
                await self.async_set_unique_id(info.uuid)
                self._abort_if_unique_id_configured(
                    updates=_identity_updates(host, info),
                    reload_on_update=True,
                )
                name = str(user_input.get(CONF_NAME) or "").strip()
                return {}, self.async_create_entry(
                    title=name or DEFAULT_TITLE,
                    data={
                        CONF_HOST: host,
                        CONF_UUID: info.uuid,
                        CONF_MAC: info.mac,
                        CONF_FIRMWARE: info.firmware_version,
                        CONF_HW_VERSION: info.hardware_version,
                        CONF_MODEL: MODEL,
                    },
                    options={CONF_SCAN_INTERVAL: scan},
                )
        return errors, None

    async def _async_probe(self, host: str) -> SystemInfo:
        client = EM16Client(host)
        try:
            return await client.async_get_system()
        finally:
            await client.async_close()

    def _log_probe_failure(self, host: str, err: Exception) -> None:
        """Log the transport error. Warning is visible in the HA system log."""
        _LOGGER.warning(
            "Refoss EM16 at %s failed during setup: %s",
            host,
            err,
            exc_info=err,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        _config_entry: ConfigEntry,
    ) -> RefossEM16OptionsFlow:
        """Return the scan-interval options flow.

        The flow manager passes the config entry. OptionsFlow reads it from
        hass after the manager has attached the handler.
        """
        return RefossEM16OptionsFlow()


class RefossEM16OptionsFlow(OptionsFlowWithReload):
    """Change how often the EM16 is polled."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the scan interval."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                scan = parse_scan_interval(user_input[CONF_SCAN_INTERVAL])
            except (KeyError, ValueError):
                errors[CONF_SCAN_INTERVAL] = "invalid_scan_interval"
            else:
                return self.async_create_entry(
                    title="",
                    data={CONF_SCAN_INTERVAL: scan},
                )

        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        schema = vol.Schema(
            {vol.Required(CONF_SCAN_INTERVAL, default=current): _scan_selector()}
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)


def _identity_updates(host: str, info: SystemInfo) -> dict[str, str]:
    return {
        CONF_HOST: host,
        CONF_MAC: info.mac,
        CONF_FIRMWARE: info.firmware_version,
        CONF_HW_VERSION: info.hardware_version,
    }
