"""Config-Flow: Bluetooth-Erkennung (Pumpen von AquaIllumination) oder Auswahl in der Liste."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from . import decode
from . import protocol as p
from .const import AI_COMPANY_ID, CONF_ADDRESS, CONF_MODEL, CONF_SERIAL, DOMAIN


def _advert(info: bluetooth.BluetoothServiceInfoBleak) -> decode.Advertisement | None:
    payload = info.manufacturer_data.get(AI_COMPANY_ID)
    adv = decode.parse_advertisement(payload) if payload else None
    return adv if adv and adv.model in decode.PUMP_MODELS else None


class AquaIlluminationConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._found: dict[str, tuple[str, decode.Advertisement]] = {}  # serial -> (address, adv)

    async def _finish(self, serial: str) -> ConfigFlowResult:
        address, adv = self._found[serial]
        await self.async_set_unique_id(serial)
        self._abort_if_unique_id_configured(updates={CONF_ADDRESS: address})
        name = f"{decode.PUMP_MODELS[adv.model]} {serial[-4:]}"
        return self.async_create_entry(title=name, data={CONF_ADDRESS: address, CONF_SERIAL: serial, CONF_MODEL: adv.model})

    async def async_step_bluetooth(self, discovery_info: bluetooth.BluetoothServiceInfoBleak) -> ConfigFlowResult:
        adv = _advert(discovery_info)
        if adv is None:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(adv.serial)
        self._abort_if_unique_id_configured(updates={CONF_ADDRESS: discovery_info.address})
        self._found = {adv.serial: (discovery_info.address, adv)}
        self.context["title_placeholders"] = {"name": f"{decode.PUMP_MODELS[adv.model]} {adv.serial[-4:]}"}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        serial = next(iter(self._found))
        if user_input is not None:
            return await self._finish(serial)
        adv = self._found[serial][1]
        return self.async_show_form(step_id="confirm", description_placeholders={
            "name": decode.PUMP_MODELS[adv.model], "serial": serial})

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self._finish(user_input[CONF_SERIAL])
        configured = {e.unique_id for e in self._async_current_entries(include_ignore=False)}
        for info in bluetooth.async_discovered_service_info(self.hass, connectable=True):
            adv = _advert(info)
            if adv and adv.serial not in configured:
                self._found[adv.serial] = (info.address, adv)
        if not self._found:
            return self.async_abort(reason="no_devices_found")
        options = {s: f"{decode.PUMP_MODELS[a.model]} {s}" for s, (_, a) in self._found.items()}
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required(CONF_SERIAL): vol.In(options)}))
