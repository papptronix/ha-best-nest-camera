"""binary_sensor.bestnest_package_at_the_door: the package watch saw a package left at the door (watches.py)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    if hass.data[DOMAIN]["watches"].pkg.get("camera"):
        add([PackageSensor(hass)])


class PackageSensor(BinarySensorEntity):
    _attr_name = "Best Nest Camera package at the door"
    _attr_unique_id = f"{DOMAIN}_package_at_the_door"
    _attr_icon = "mdi:package-variant-closed"
    _attr_should_poll = False
    entity_id = "binary_sensor.bestnest_package_at_the_door"

    def __init__(self, hass: HomeAssistant) -> None:
        self._w = hass.data[DOMAIN]["watches"]

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._w.add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return bool(self._w.package.get("on"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        t = self._w.package.get("seen_at")
        first = self._w.package.get("since") or t
        return {"seen_at": dt_util.utc_from_timestamp(t).isoformat() if t and self.is_on else None,   # the newest one
                "what": self._w.package.get("what") if self.is_on else None,
                "since": dt_util.utc_from_timestamp(first).isoformat() if first and self.is_on else None}
