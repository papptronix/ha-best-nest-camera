"""Best Nest Camera last event: when the add-on last added a file (and which camera, which day), so the card refreshes;
and what is being recorded right now (`recording`), so the card can show it before its file is there."""
from __future__ import annotations

import copy

from collections.abc import Callable
from datetime import datetime
import re
from typing import Any

from homeassistant.components.sensor import RestoreSensor, SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from . import _names
from .const import DOMAIN, EVENT_RECORDING, EVENT_UPDATE

RECORDING_MAX = 240  # s: a recording (90 s at most, then its pictures are made) not saved by then never will be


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
    _unrecorded_attributes = frozenset({"recording"})

    def __init__(self) -> None:
        self._attr_native_value: datetime | None = None
        self._attrs: dict[str, Any] = {}
        self._recording: dict[str, dict[str, Any]] = {}   # "<day>/<HHMMSS>.<stream>" (what its files start with) -> it
        self._ends: dict[str, Callable[[], None]] = {}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # (copies: Home Assistant compares with the state it holds)
        return {**self._attrs, "recording": copy.deepcopy(list(self._recording.values()))}

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_sensor_data()
        if last and isinstance(last.native_value, datetime):
            self._attr_native_value = last.native_value
        self.async_on_remove(self.hass.bus.async_listen(EVENT_UPDATE, self._on_update))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_RECORDING, self._on_recording))
        self.async_on_remove(lambda: [stop() for stop in self._ends.values()])

    @callback
    def _on_recording(self, event: Event) -> None:
        d = {k: str(event.data.get(k) or "") for k in ("stream", "day", "time", "kind", "zone")}
        if not (re.fullmatch(r"[a-z0-9_]+", d["stream"]) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["day"])
                and re.fullmatch(r"\d{6}", d["time"]) and re.fullmatch(r"[a-z]+", d["kind"])
                and re.fullmatch(r"[A-Za-z0-9-]+", d["zone"])):
            return
        key = f"{d['day']}/{d['time']}.{d['stream']}"
        r = self._recording.get(key)
        if r is None:
            r = self._recording[key] = {"stream": d["stream"], "day": d["day"], "time": d["time"], "kinds": [], "zones": []}

            @callback
            def give_up(_: datetime) -> None:
                self._ends.pop(key, None)
                if self._recording.pop(key, None):
                    self.async_write_ha_state()
            self._ends[key] = async_call_later(self.hass, RECORDING_MAX, give_up)
        if d["kind"] not in r["kinds"]:
            r["kinds"].append(d["kind"])
        if d["zone"] != "-" and d["zone"] not in r["zones"]:
            r["zones"].append(d["zone"])
        self.async_write_ha_state()

    @callback
    def _on_update(self, event: Event) -> None:
        d = event.data
        self._attr_native_value = dt_util.utcnow()
        self._attrs = {k: d.get(k) for k in ("stream", "day", "file") if d.get(k)}
        key = f"{d.get('day')}/{'.'.join(str(d.get('file') or '').split('.')[:2])}"   # saved: no longer being recorded
        self._recording.pop(key, None)
        if stop := self._ends.pop(key, None):
            stop()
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
