"""Best Nest Camera setup: one step (the add-on does the recording; this shows it). Options: an AI task (alert descriptions, timeline captions), your cars, alert views."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (EntitySelector, EntitySelectorConfig, NumberSelector, NumberSelectorConfig,
                                            NumberSelectorMode, ObjectSelector, SelectOptionDict, SelectSelector, SelectSelectorConfig,
                                            SelectSelectorMode, TextSelector, TextSelectorConfig)

from .const import (CONF_AI_TASK, CONF_CARS, CONF_REC_ALWAYS, CONF_REC_NEVER, CONF_RULES, CONF_SECURITY, CONF_SLOTS,
                    CONF_TABS, CONF_TITLE, DEFAULT_TITLE, DOMAIN, SLOTS)
from .presets import PRESETS, build
from .rules import validate


class BestNestFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="Best Nest Camera", data={})
        return self.async_show_form(step_id="user",
                                    description_placeholders={"repo": "https://github.com/papptronix/ha-best-nest-camera"})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BestNestOptions()


class BestNestOptions(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            start = user_input.pop("start_from", "keep")
            data = {k: v for k, v in user_input.items() if v}
            if str(data.get(CONF_TITLE, "")).strip() in ("", DEFAULT_TITLE):
                data.pop(CONF_TITLE, None)   # the default name: nothing to keep
            elif CONF_TITLE in data:
                data[CONF_TITLE] = data[CONF_TITLE].strip()
            if CONF_SLOTS in data:
                data[CONF_SLOTS] = int(data[CONF_SLOTS])
            if start in PRESETS:
                self._data, self._preset = data, start   # next: which cameras watch what
                return await self.async_step_starter()
            try:
                validate(data.get(CONF_RULES), data.get(CONF_SECURITY))
            except vol.Invalid:
                errors["base"] = "invalid_rules"
            else:
                return self.async_create_entry(data=data)
        cams = self.hass.data.get(DOMAIN, {}).get("cameras", {})
        pick = SelectSelector(SelectSelectorConfig(
            options=[SelectOptionDict(value=k, label=v) for k, v in sorted(cams.items(), key=lambda kv: kv[1].lower())],
            multiple=True, mode=SelectSelectorMode.LIST))
        schema = vol.Schema({
            vol.Optional(CONF_TITLE, description={"suggested_value": self.config_entry.options.get(CONF_TITLE) or DEFAULT_TITLE}):
                TextSelector(),
            vol.Optional(CONF_REC_ALWAYS, description={"suggested_value": self.config_entry.options.get(CONF_REC_ALWAYS)}): pick,
            vol.Optional(CONF_REC_NEVER, description={"suggested_value": self.config_entry.options.get(CONF_REC_NEVER)}): pick,
            vol.Optional(CONF_AI_TASK, description={"suggested_value": self.config_entry.options.get(CONF_AI_TASK)}):
                EntitySelector(EntitySelectorConfig(domain="ai_task")),
            vol.Optional(CONF_CARS, description={"suggested_value": self.config_entry.options.get(CONF_CARS)}):
                TextSelector(TextSelectorConfig(multiline=True)),
            vol.Optional(CONF_SLOTS, default=int(self.config_entry.options.get(CONF_SLOTS, SLOTS))):
                NumberSelector(NumberSelectorConfig(min=2, max=60, mode=NumberSelectorMode.BOX)),
            vol.Optional("start_from", default="keep"): SelectSelector(SelectSelectorConfig(
                options=["keep", *PRESETS], translation_key="start_from", mode=SelectSelectorMode.DROPDOWN)),
            vol.Optional(CONF_RULES, description={"suggested_value": self.config_entry.options.get(CONF_RULES)}):
                ObjectSelector(),
            vol.Optional(CONF_SECURITY, description={"suggested_value": self.config_entry.options.get(CONF_SECURITY)}):
                ObjectSelector(),
            vol.Optional(CONF_TABS, description={"suggested_value": self.config_entry.options.get(CONF_TABS)}):
                ObjectSelector(),
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)

    async def async_step_starter(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A starting point for the alert rules: which cameras watch the front, the yard and the inside."""
        if user_input is not None:
            rules, settings = build(self._preset, user_input.get("front", []), user_input.get("yard", []),
                                    user_input.get("inside", []), user_input.get("doors", []),
                                    user_input.get("motion", []), user_input.get("notify", []), user_input.get("guest"))
            return self.async_create_entry(data={**self._data, CONF_RULES: rules, CONF_SECURITY: settings})
        cams = self.hass.data.get(DOMAIN, {}).get("cameras", {})
        options = [SelectOptionDict(value=k, label=v) for k, v in sorted(cams.items(), key=lambda kv: kv[1].lower())]
        pick = SelectSelector(SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST))
        notify = sorted(f"notify.{s}" for s in self.hass.services.async_services().get("notify", {}) if s.startswith("mobile_app_"))
        schema = vol.Schema({
            vol.Optional("front", default=[]): pick,
            vol.Optional("yard", default=[]): pick,
            vol.Optional("inside", default=[]): pick,
            vol.Optional("doors", default=[]): EntitySelector(EntitySelectorConfig(domain=["binary_sensor", "lock"], multiple=True)),
            vol.Optional("motion", default=[]): EntitySelector(EntitySelectorConfig(domain="binary_sensor", multiple=True)),
            vol.Required("notify", default=notify): SelectSelector(SelectSelectorConfig(
                options=notify, multiple=True, custom_value=True, mode=SelectSelectorMode.DROPDOWN)),
            vol.Optional("guest"): EntitySelector(EntitySelectorConfig(domain=["input_boolean", "switch"])),
        })
        return self.async_show_form(step_id="starter", data_schema=schema)
