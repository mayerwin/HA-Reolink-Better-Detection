"""Settings page: which phones get the messages, and when they are quiet. Everything else has a default that fits, or is set in YAML (options.py)."""
from __future__ import annotations

import json

import voluptuous as vol

from homeassistant.config_entries import SOURCE_IMPORT, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector as s

from .options import DOMAIN

KINDS = ["person", "vehicle"]


def form(hass, now):
    phones = sorted(f"notify.{n}" for n in hass.services.async_services_for_domain("notify") if n.startswith("mobile_app_"))
    quiet = now.get("quiet") or {}
    many = lambda o: s.SelectSelector(s.SelectSelectorConfig(options=o, multiple=True))
    return vol.Schema({
        vol.Optional("phones", default=now.get("phones", [])): s.SelectSelector(s.SelectSelectorConfig(options=sorted({*phones, *now.get("phones", [])}), multiple=True)),
        vol.Optional("kinds", default=now.get("kinds", KINDS)): many(KINDS),
        vol.Optional("group", default=now.get("group", False)): s.BooleanSelector(),
        vol.Optional("quiet_entity", description={"suggested_value": quiet.get("entity")}): s.EntitySelector(),
        vol.Optional("quiet_states", description={"suggested_value": ", ".join(quiet.get("states", []))}): s.TextSelector(),
    })


def read(d):
    out = {"phones": d.get("phones", []), "kinds": d.get("kinds", KINDS), "group": d.get("group", False)}
    states = [x.strip() for x in d.get("quiet_states", "").split(",") if x.strip()]
    if d.get("quiet_entity") and states:
        out["quiet"] = {"entity": d["quiet_entity"], "states": states}
    return out


class Flow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if "mqtt" not in self.hass.config.components:
            return self.async_abort(reason="mqtt_missing")
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=form(self.hass, {}))
        return self.async_create_entry(title="Camera detection", data={}, options=read(user_input))

    async def async_step_mqtt(self, discovery_info):
        """The detection was heard on the broker (manifest.json: its list of cameras)."""
        await self.async_set_unique_id(DOMAIN)
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        try:
            n = len(json.loads(discovery_info.payload)["cameras"])
        except (ValueError, KeyError, TypeError):
            n = 0
        if not n:
            return self.async_abort(reason="not_ours")
        self.context["title_placeholders"] = {"name": f"Camera detection ({n} camera{'s' if n > 1 else ''})"}
        return await self.async_step_user()

    async def async_step_import(self, data):
        """The YAML configuration: always as it is written there now."""
        if old := next(iter(self._async_current_entries()), None):
            if old.data != data:
                self.hass.config_entries.async_update_entry(old, data=data)
            return self.async_abort(reason="single_instance_allowed")
        return self.async_create_entry(title="Camera detection", data=data)

    @staticmethod
    @callback
    def async_get_options_flow(entry):
        return Options()


class Options(OptionsFlow):
    async def async_step_init(self, user_input=None):
        if self.config_entry.source == SOURCE_IMPORT:
            return self.async_abort(reason="yaml")
        if user_input is None:
            return self.async_show_form(step_id="init", data_schema=form(self.hass, self.config_entry.options))
        return self.async_create_entry(data=read(user_input))
