"""Best Nest Camera switches: Alerts disarmed, Vacation mode, AI descriptions, AI false-alarm check (the alert rules read them)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN

SWITCHES = {
    # key: (entity id suffix, name, icon on, icon off, default)
    "disarmed": ("alerts_disarmed", "Alerts disarmed", "mdi:shield-off-outline", "mdi:shield-check", False),
    "vacation": ("vacation_mode", "Vacation mode", "mdi:airplane", "mdi:airplane-off", False),
    "describe": ("ai_alert_descriptions", "AI alert descriptions", "mdi:image-text", "mdi:image-off-outline", True),
    "verify": ("ai_false_alarm_check", "AI false-alarm check", "mdi:account-search", "mdi:account-off-outline", True),
}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([RuleSwitch(hass, k) for k in SWITCHES])


class RuleSwitch(SwitchEntity, RestoreEntity):
    _attr_should_poll = False

    def __init__(self, hass: HomeAssistant, key: str) -> None:
        self.key = key
        suffix, name, self._on_icon, self._off_icon, self._default = SWITCHES[key]
        self._attr_name = f"Best Nest Camera {name}"
        self._attr_unique_id = f"{DOMAIN}_{suffix}"
        self.entity_id = f"switch.bestnest_{suffix}"

    @property
    def _sec(self):
        return self.hass.data[DOMAIN]["security"]

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_state()
        self._sec.switch[self.key] = (last.state == "on") if last and last.state in ("on", "off") else self._default
        self.async_on_remove(self._sec.add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return bool(self._sec.switch.get(self.key))

    @property
    def icon(self) -> str:
        return self._on_icon if self.is_on else self._off_icon

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._sec.set_switch(self.key, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._sec.set_switch(self.key, False)
