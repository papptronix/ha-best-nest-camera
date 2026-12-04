"""Best Nest Camera last event: when the add-on last added a file (and which camera, which day), so the card refreshes."""
from __future__ import annotations

import copy

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import RestoreSensor, SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import _names
from .const import DOMAIN, EVENT_UPDATE


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    add([LastEventSensor(), TimelineSensor(hass), SecuritySensor(hass)])


class TimelineSensor(SensorEntity):
    """How many timeline entries are new since "Mark as seen"; the entries (newest first) in its attributes."""

    _attr_name = "Best Nest Camera timeline"
    _attr_unique_id = f"{DOMAIN}_timeline"
    _attr_icon = "mdi:timeline-clock-outline"
    _attr_should_poll = False
    _unrecorded_attributes = frozenset({"entries", "looks", "last_person"})  # the list changes with every event: not in the history database

    def __init__(self, hass: HomeAssistant) -> None:
        self._tl = hass.data[DOMAIN]["timeline"]

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._tl.add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> int:
        return self._tl.unseen

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        names = _names(self.hass.data[DOMAIN].get("cameras", {}))
        # Copies: the timeline changes its lists in place, and Home Assistant compares the new attributes with the
        # state it holds, which would point at the same (already changed) lists: "no change", nothing written.
        return copy.deepcopy({"seen_at": self._tl.seen_at, "entries": [
            {**e, "n": names.get(e["s"], e["s"])} for e in self._tl.entries[:30]],
            "looks": self._tl.looks, "last_person": self._tl.last_person})


class LastEventSensor(RestoreSensor):
    _attr_name = "Best Nest Camera last event"
    _attr_unique_id = f"{DOMAIN}_last_event"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:cctv"
    _attr_should_poll = False

    def __init__(self) -> None:
        self._attr_native_value: datetime | None = None
        self._attrs: dict[str, Any] = {}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._attrs

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_sensor_data()
        if last and isinstance(last.native_value, datetime):
            self._attr_native_value = last.native_value
        self.async_on_remove(self.hass.bus.async_listen(EVENT_UPDATE, self._on_update))

    @callback
    def _on_update(self, event: Event) -> None:
        d = event.data
        self._attr_native_value = dt_util.utcnow()
        self._attrs = {k: d.get(k) for k in ("stream", "day", "file") if d.get(k)}
        self.async_write_ha_state()


ICONS = {"Disarmed": "mdi:shield-off-outline", "Guest home": "mdi:shield-account", "Vacation": "mdi:shield-airplane",
         "Away": "mdi:shield-lock", "Night": "mdi:shield-moon", "Home": "mdi:shield-home"}


class SecuritySensor(SensorEntity):
    """Which alerts are on right now: Disarmed / Guest home / Vacation / Away / Night / Home; snoozes in attributes."""

    _attr_name = "Best Nest Camera security"
    _attr_unique_id = f"{DOMAIN}_security"
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(ICONS)
    entity_id = "sensor.bestnest_security"

    def __init__(self, hass: HomeAssistant) -> None:
        self._sec = hass.data[DOMAIN]["security"]

    async def async_added_to_hass(self) -> None:
        from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
        from datetime import timedelta
        self.async_on_remove(self._sec.add_listener(self.async_write_ha_state))

        @callback
        def refresh(*_: Any) -> None:
            self.async_write_ha_state()
        watch = [e for e in (self._sec.s.get("presence"), self._sec.s.get("guest"), "sun.sun") if e]
        self.async_on_remove(async_track_state_change_event(self.hass, watch, refresh))
        # the night template and snoozes running out
        self.async_on_remove(async_track_time_interval(self.hass, refresh, timedelta(minutes=1)))

    @property
    def native_value(self) -> str:
        return self._sec.status()

    @property
    def icon(self) -> str:
        return ICONS.get(self._sec.status(), "mdi:shield")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        import time as _t
        snz = {k or "all": dt_util.utc_from_timestamp(v).isoformat() for k, v in self._sec.d.get("snooze", {}).items()
               if v > _t.time()}
        # snoozed: the running snoozes ({"all": ..., "<rule>": ...}); the modes (away, night, ...) besides
        return {**{k: v for k, v in self._sec.modes().items() if k != "snoozed"}, "snoozed_until": snz.get("all"),
                "snoozed": snz}
