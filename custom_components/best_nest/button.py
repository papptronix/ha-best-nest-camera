"""Best Nest Camera buttons: Snooze alerts 15 min ("It's me"), Reset away alert."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .rules import SNOOZE_MINUTES


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([SnoozeButton(), ResetButton()])


class SnoozeButton(ButtonEntity):
    _attr_name = "Best Nest Camera snooze alerts 15 min"
    _attr_unique_id = f"{DOMAIN}_snooze_15_min"
    _attr_icon = "mdi:bell-sleep"
    entity_id = "button.bestnest_snooze_15_min"

    async def async_press(self) -> None:
        self.hass.data[DOMAIN]["security"].snooze(SNOOZE_MINUTES)


class ResetButton(ButtonEntity):
    _attr_name = "Best Nest Camera reset away alert"
    _attr_unique_id = f"{DOMAIN}_reset_away_alert"
    _attr_icon = "mdi:shield-refresh"
    entity_id = "button.bestnest_reset_away_alert"

    async def async_press(self) -> None:
        await self.hass.data[DOMAIN]["security"].reset()
