"""Best Nest Camera alert rules: which camera (or sensor) alerts when, how loudly, and the switches that quiet them.

A rule says what sets it off (Nest camera events, optionally only in some of a camera's zones, or sensors), when it
counts (away, home, night, vacation, plus any templates), and what goes out (title, message, level, buttons). It then
sends the alert through best_nest.send_alert (live view, recording, AI looks). Every rule that triggers fires the
event `bestnest_alerted` {rule, sent, reason, level, camera, kind, zone, entity_id, title}, so automations can add
their own response (lights, sirens), also when the notification itself was held back (snoozed, quiet, cooldown).

Modes (option `security`):
- away: nobody home (the `presence` entity, default zone.home, is 0) and the optional `guest` switch is off
- home: the opposite; night: the `night` template (default: the sun is down); vacation: away + Vacation mode on
Switches: Alerts disarmed (everything off; re-armed when someone arrives or the last person leaves, and at `rearm_at`),
Vacation mode, AI descriptions, AI false-alarm check. Buttons: Snooze 15 min ("It's me"), Reset away alert (disarms
and fires `bestnest_reset`). Notification buttons: reset, its_me (all alerts 15 min), snooze (this rule: 5 min,
15 min, 1 hour, or the rule's `snooze_for`) and per-rule "Snooze N hours" (`snooze_hours`); respond (doorbells only:
"Respond" opens the setting `respond_url`, default the Google Home app, where the doorbell's Quick Responses are: Google's
camera API takes no audio in, so Best Nest can't send them itself, tested 2026-12-12).

Events are deduplicated by Nest's event id, so a quick copy of an event (e.g. from a doorbell's event entity) and
Nest's later original alert once.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any

import voluptuous as vol

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
EVENT_ALERTED = "bestnest_alerted"
EVENT_RESET = "bestnest_reset"
KINDS = {"camera_person": "person", "camera_motion": "motion", "camera_sound": "sound", "doorbell_chime": "ring"}
TITLES = {"person": "Person seen", "motion": "Motion", "sound": "Sound", "ring": "Doorbell"}
LEVELS = ("critical", "time-sensitive", "active", "passive")
ACTION_RESET, ACTION_ITS_ME, ACTION_SNOOZE = "BESTNEST_RESET", "BESTNEST_ITS_ME", "BESTNEST_SNOOZE"
SNOOZE_RULE = re.compile(r"^BESTNEST_SNOOZE_([a-z0-9_]+)_(\d+)([HM])$")   # this rule, N hours / minutes
SNOOZE_MINUTES = 15


def _dur(minutes: int) -> str:
    """5 -> "5 min", 60 -> "1 hour", 90 -> "90 min", 180 -> "3 hours"."""
    if minutes % 60:
        return f"{minutes} min"
    h = minutes // 60
    return f"{h} hour{'s' if h > 1 else ''}"
SEEN_KEEP = 600  # seconds a Nest event id is remembered (the late original can be ~1 min behind its quick copy)
# A ring this soon after the same rule's alert from the same camera replaces that notification (same tag) instead of
# adding a second one: the visitor seen at the door, then pressing the bell, is one notification that becomes "Doorbell".
RING_REPLACES = 120  # seconds
SENSOR_NAME = re.compile(r"(?i)\s*motion( sensor)?( motion)?$")

_tpl = vol.Any(cv.string, bool, int, float, list)
RULE = vol.Schema({
    vol.Required("id"): vol.Match(r"^[a-z0-9_]{1,40}$"),
    vol.Optional("name", default=""): cv.string,
    vol.Optional("cameras", default=[]): vol.All(cv.ensure_list, [cv.string]),      # streams
    vol.Optional("events", default=["person"]): vol.All(cv.ensure_list, [vol.In(list(TITLES))]),
    vol.Optional("zones", default={}): {cv.string: vol.All(cv.ensure_list, [cv.string])},  # stream -> zones ("*" any named)
    vol.Optional("entities", default=[]): vol.All(cv.ensure_list, [cv.entity_id]),  # binary sensors (on) / event entities
    vol.Optional("when", default=["any"]): vol.All(cv.ensure_list, [vol.In(["any", "away", "home", "night", "vacation"])]),
    vol.Optional("conditions", default=[]): vol.All(cv.ensure_list, [cv.string]),  # templates, all true
    vol.Optional("level", default="critical"): cv.string,                           # or a template
    vol.Optional("soften_when"): cv.string,     # template: critical -> time-sensitive
    vol.Optional("quiet_when"): cv.string,      # template: not sent (the event still fires)
    vol.Optional("snooze", default=True): cv.boolean,   # "Snooze 15 min" / "It's me" hold it back
    vol.Optional("snooze_hours", default=[]): vol.All(cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=1, max=24))]),
    # the "snooze" button's choices, in minutes: each mutes this rule that long
    vol.Optional("snooze_for", default=[5, 15, 60]): vol.All(cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=1, max=1440))]),
    vol.Optional("always", default=[]): vol.All(cv.ensure_list, [vol.In(list(TITLES))]),  # kinds that ignore snooze/quiet/cooldown
    vol.Optional("title", default="{{ event_title }}"): cv.string,
    vol.Optional("message", default="{{ camera_name }}"): cv.string,
    vol.Optional("camera"): cv.string,          # template: the camera to show (stream or camera entity)
    vol.Optional("buttons", default=[]): vol.Any(cv.string, vol.All(cv.ensure_list, [vol.In(["reset", "its_me", "snooze", "respond"])])),
    vol.Optional("cooldown", default=0): vol.All(vol.Coerce(float), vol.Range(min=0, max=1440)),  # minutes
    vol.Optional("cooldown_group"): cv.string,
    vol.Optional("cooldown_reset", default=[]): vol.All(cv.ensure_list, [cv.entity_id]),
    vol.Optional("ignore_while_cleaning", default=[]): vol.All(cv.ensure_list, [cv.entity_id]),
    vol.Optional("perimeter"): {vol.Required("sides"): {cv.string: vol.All(cv.ensure_list, [cv.string])},
                                vol.Optional("window", default=180): vol.Coerce(int),
                                vol.Optional("names", default={}): {cv.string: cv.string}},
    vol.Optional("notify"): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional("vars", default={}): dict,
}, extra=vol.PREVENT_EXTRA)
# A doorbell's "Respond" (its notifications and its page): the Google Home app, where its Quick Responses and talk are.
# A web link the app claims on iPhone (home.google.com's apple-app-site-association: /home-app/*): "googlehome://" isn't
# its scheme (owner 2026-12-12: it didn't open). Android opens the same link in the app or the browser.
RESPOND_URL = "https://home.google.com/home-app/"


def doorbells(hass: HomeAssistant, devices: dict[str, str]) -> list[str]:
    """The streams that are doorbells (their Nest device's model or name says so)."""
    reg = dr.async_get(hass)
    out = []
    for stream, device in devices.items():
        dev = reg.async_get(device)
        if dev and "doorbell" in f"{dev.model or ''} {dev.name or ''}".lower():
            out.append(stream)
    return out


SETTINGS = vol.Schema({
    vol.Optional("presence", default="zone.home"): cv.entity_id,
    vol.Optional("guest"): cv.entity_id,
    vol.Optional("night", default="{{ is_state('sun.sun', 'below_horizon') }}"): cv.string,
    vol.Optional("rearm_at", default="06:00:00"): cv.time,
    vol.Optional("notify", default=[]): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional("reset_notify", default=[]): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional("broad_zones", default="(?i)sidewalk|street|road"): cv.string,
    vol.Optional("default_zone", default={}): {cv.string: cv.string},   # stream -> zone named when Nest gives none
    vol.Optional("tap", default={}): {cv.string: cv.string},            # stream -> where tapping the alert opens
    vol.Optional("seconds", default=20): vol.All(vol.Coerce(int), vol.Range(min=5, max=60)),
    vol.Optional("respond_url", default=RESPOND_URL): cv.string,        # the doorbells' Respond button ("" = none)
    vol.Optional("vars", default={}): dict,
    # AI watches (watches.py)
    vol.Optional("package"): {vol.Required("camera"): cv.string, vol.Optional("door"): cv.entity_id,
                              vol.Optional("notify", default=[]): vol.All(cv.ensure_list, [cv.string]),
                              vol.Optional("url"): cv.string,
                              # minutes: while nobody is home a look at least this often by daylight (0 = never), and
                              # every_night after dark (0 = not then); with it also looks while a package lies there
                              vol.Optional("every", default=0): vol.Any(0, vol.All(vol.Coerce(int), vol.Range(min=10, max=240))),
                              vol.Optional("every_night", default=120): vol.Any(0, vol.All(vol.Coerce(int), vol.Range(min=30, max=720)))},
    vol.Optional("garage"): {vol.Required("camera"): cv.string, vol.Required("door"): cv.entity_id,
                             vol.Optional("people", default=[]): vol.All(cv.ensure_list, [cv.entity_id]),
                             vol.Optional("notify", default=[]): vol.All(cv.ensure_list, [cv.string]),
                             vol.Optional("url"): cv.string},
    # The timeline: zones that count per camera ("*" any named zone; others = looks only), and doors to note
    vol.Optional("zones", default={}): {cv.string: vol.All(cv.ensure_list, [cv.string])},
    # Someone outside those zones: a look for maps and plans, and the camera's last person (true), or nothing at all (false)
    vol.Optional("passers", default=True): cv.boolean,
    vol.Optional("doors", default={}): {cv.entity_id: {vol.Optional("name"): cv.string, vol.Optional("on"): cv.string,
                                                       vol.Optional("off"): cv.string,
                                                       vol.Optional("cameras", default=[]): vol.All(cv.ensure_list, [cv.string])}},
}, extra=vol.PREVENT_EXTRA)


def validate(rules: Any, settings: Any) -> tuple[list[dict], dict]:
    return [RULE(r) for r in (rules or [])], SETTINGS(settings or {})


class Security:
    """The rules engine and the switches it reads."""

    def __init__(self, hass: HomeAssistant, rules: list[dict], settings: dict, devices: Callable[[], dict[str, str]]) -> None:
        self.hass = hass
        self.rules = rules
        self.s = settings
        self.devices = devices          # stream -> HA device id (the add-on's .devices.json)
        self.store: Store[dict[str, Any]] = Store(hass, 1, "best_nest.security")
        self.d: dict[str, Any] = {}
        self.switch: dict[str, bool] = {"disarmed": False, "vacation": False, "describe": True, "verify": True}
        self._seen: dict[str, float] = {}
        self._tags: dict[tuple[str, str], tuple[float, str]] = {}   # (rule, stream) -> last alert's time and tag
        self._unsubs: list[Callable[[], None]] = []
        self._listeners: list[Callable[[], None]] = []

    # ---- state ----
    async def async_load(self) -> None:
        self.d = await self.store.async_load() or {}
        for k in ("snooze", "last_sent", "sightings"):
            self.d.setdefault(k, {})
        hass = self.hass
        self._unsubs.append(hass.bus.async_listen("nest_event", self._on_nest))
        self._unsubs.append(hass.bus.async_listen("mobile_app_notification_action", self._on_action))
        ents = sorted({e for r in self.rules for e in r["entities"]})
        if ents:
            self._unsubs.append(async_track_state_change_event(hass, ents, self._on_entity))
        resets = sorted({e for r in self.rules for e in r["cooldown_reset"]})
        if resets:
            self._unsubs.append(async_track_state_change_event(hass, resets, self._on_cooldown_reset))
        self._unsubs.append(async_track_state_change_event(hass, [self.s["presence"]], self._on_presence))
        t = self.s["rearm_at"]
        self._unsubs.append(async_track_time_change(hass, self._rearm, hour=t.hour, minute=t.minute, second=t.second))

    def unload(self) -> None:
        for u in self._unsubs:
            u()
        self._unsubs.clear()

    def add_listener(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn)

    def _changed(self) -> None:
        self.store.async_delay_save(lambda: self.d, 2)
        for fn in list(self._listeners):
            fn()

    def set_switch(self, key: str, on: bool) -> None:
        self.switch[key] = on
        for fn in list(self._listeners):
            fn()

    @property
    def snoozed_until(self) -> float:
        return float(self.d["snooze"].get("", 0))

    def snooze(self, minutes: float, rule: str = "") -> None:
        self.d["snooze"][rule] = time.time() + minutes * 60
        self._changed()

    def _snoozed(self, rule: str = "") -> bool:
        return float(self.d["snooze"].get(rule, 0)) > time.time()

    def modes(self) -> dict[str, bool]:
        st = self.hass.states.get(self.s["presence"])
        try:
            count = int(float(st.state)) if st else 1
        except ValueError:
            count = 1
        guest = bool(self.s.get("guest")) and self.hass.states.is_state(self.s["guest"], "on")
        away = count == 0 and not guest
        night = self._true(self.s["night"], {})
        return {"away": away, "home": not away, "night": night, "vacation": away and self.switch["vacation"],
                "guest": guest, "snoozed": self._snoozed(), "disarmed": self.switch["disarmed"]}

    def status(self) -> str:
        m = self.modes()
        if m["disarmed"]:
            return "Disarmed"
        if m["guest"]:
            return "Guest home"
        if m["vacation"]:
            return "Vacation"
        if m["away"]:
            return "Away"
        return "Night" if m["night"] else "Home"

    # ---- templates ----
    def _render(self, tpl: Any, variables: dict, text: bool = False) -> Any:
        if not isinstance(tpl, str) or ("{{" not in tpl and "{%" not in tpl):
            return tpl
        try:
            return Template(tpl, self.hass).async_render(variables, parse_result=not text)
        except Exception as err:  # noqa: BLE001 - a broken template in one rule shouldn't stop the others
            _LOGGER.warning("Best Nest Camera rule template failed (%s): %s", tpl[:80], err)
            return "" if text else None

    def _true(self, tpl: Any, variables: dict) -> bool:
        v = self._render(tpl, variables)
        return v is True or (isinstance(v, str) and v.strip().lower() == "true") or (isinstance(v, (int, float)) and bool(v))

    # ---- triggers ----
    @callback
    def _on_nest(self, event: Event) -> None:
        data = event.data
        kind = KINDS.get(str(data.get("type")))
        dev = data.get("device_id")
        stream = next((s for s, d in self.devices().items() if d == dev), None)
        if not kind or not stream:
            return
        now = time.time()
        self._seen = {k: t for k, t in self._seen.items() if now - t < SEEN_KEEP}
        nid = str(data.get("nest_event_id") or "")
        if nid:
            if nid in self._seen:
                return
            self._seen[nid] = now
        zones = [z for z in (data.get("zones") or []) if isinstance(z, str)]
        named = [z for z in zones if z]
        broad = re.compile(self.s["broad_zones"])
        zone = (next((z for z in named if not broad.search(z)), None) or (named[0] if named else "")
                or (self.s["default_zone"].get(stream, "") if kind != "ring" else ""))
        device = dr.async_get(self.hass).async_get(dev)
        cam_name = (device.name_by_user or device.name) if device else stream
        attachment = data.get("attachment") or {}
        v = {"event": kind, "zone": zone, "zones": zones, "camera": stream, "camera_name": cam_name,
             "event_title": TITLES[kind] + (f" • {zone}" if zone else ""), "entity_id": "",
             "nest_media": str(attachment.get("video") or "") if isinstance(attachment, dict) else "", "fired": now}
        for rule in self.rules:
            if stream in rule["cameras"] and kind in rule["events"] and self._zone_ok(rule, stream, kind, named):
                self.hass.async_create_task(self._fire(rule, dict(v)))

    def _zone_ok(self, rule: dict, stream: str, kind: str, named: list[str]) -> bool:
        want = rule["zones"].get(stream)
        if not want or kind == "ring":
            return True
        broad = re.compile(self.s["broad_zones"])
        if "*" in want:
            return any(not broad.search(z) for z in named)
        return any(z in want for z in named)

    @callback
    def _on_entity(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if not new or not old:
            return
        ent = new.entity_id
        if ent.startswith("event."):
            if old.state in (STATE_UNAVAILABLE, STATE_UNKNOWN) or new.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                return
            t = dt_util.parse_datetime(new.state)
            if not t or (dt_util.utcnow() - t).total_seconds() > 30:   # a replayed old press
                return
        elif not (old.state == "off" and new.state == "on"):
            return
        name = str(new.attributes.get("friendly_name") or ent)
        short = SENSOR_NAME.sub("", name)
        v = {"event": "motion", "zone": "", "zones": [], "camera": "", "camera_name": f"{short} motion sensor",
             "event_title": f"Motion • {short}", "entity_id": ent, "entity_name": name, "nest_media": "",
             "fired": time.time()}
        for rule in self.rules:
            if ent in rule["entities"] and not self._cleaning(rule):
                self.hass.async_create_task(self._fire(rule, dict(v)))

    def _cleaning(self, rule: dict) -> bool:
        for vac in rule["ignore_while_cleaning"]:
            st = self.hass.states.get(vac)
            if st and (st.state in ("cleaning", "returning") or (dt_util.utcnow() - st.last_changed).total_seconds() < 120):
                return True
        return False

    @callback
    def _on_cooldown_reset(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if not new or not old or new.state == old.state or STATE_UNAVAILABLE in (new.state, old.state):
            return
        for rule in self.rules:
            if new.entity_id in rule["cooldown_reset"]:
                self.d["last_sent"].pop(rule.get("cooldown_group") or rule["id"], None)
        self._changed()

    @callback
    def _on_presence(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        try:
            was, now = int(float(old.state)) > 0, int(float(new.state)) > 0
        except (AttributeError, TypeError, ValueError):
            return
        if was != now:
            self._rearm()
        for fn in list(self._listeners):
            fn()

    @callback
    def _rearm(self, *_: Any) -> None:
        if self.switch["disarmed"]:
            self.set_switch("disarmed", False)

    @callback
    def _on_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action in (ACTION_ITS_ME, ACTION_SNOOZE):
            self.snooze(SNOOZE_MINUTES)
        elif action == ACTION_RESET:
            self.hass.async_create_task(self.reset())
        elif m := SNOOZE_RULE.match(action):
            self.snooze(int(m.group(2)) * (60 if m.group(3) == "H" else 1), m.group(1))

    async def reset(self) -> None:
        """Reset away alert: alerts disarmed until someone arrives or leaves (or rearm_at), and `bestnest_reset`."""
        self.set_switch("disarmed", True)
        self.hass.bus.async_fire(EVENT_RESET, {})
        for t in self.s["reset_notify"]:
            domain, _, svc = t.partition(".")
            await self.hass.services.async_call(domain, svc, {
                "title": "Away Alert RESET!",
                "message": f"Somebody reset the away alert. Alerts are disarmed until someone arrives or leaves, or "
                           f"{self.s['rearm_at'].strftime('%I %p').lstrip('0')}."}, blocking=False)

    # ---- an alert ----
    async def _fire(self, rule: dict, v: dict) -> None:
        m = self.modes()
        if m["disarmed"]:
            return
        v.update(m)
        v.update(self.s["vars"])
        v.update(rule["vars"])
        v["rule"] = rule["id"]
        if p := rule.get("perimeter"):
            # Every sighting counts for the next one, whatever the mode; the alert needs another side seen recently.
            side = next((sd for sd, cams in p["sides"].items() if v["camera"] in cams), None)
            if not side:
                return
            sightings = self.d["sightings"]
            others = sorted(([t, sd] for sd, t in sightings.items() if sd != side and v["fired"] - t <= p["window"]),
                            reverse=True)
            sightings[side] = v["fired"]
            self._changed()
            if not others:
                return
            v.update({"side": side, "others": others, "names": p["names"] or {}})
        if "any" not in rule["when"] and not any(m.get(w) for w in rule["when"]):
            return
        if not all(self._true(c, v) for c in rule["conditions"]):
            return
        always = v["event"] in rule["always"]
        key = rule.get("cooldown_group") or rule["id"]
        if not always and rule["cooldown"] and time.time() - float(self.d["last_sent"].get(key, 0)) < rule["cooldown"] * 60:
            self._event(rule, v, False, "cooldown", "")
            return
        level = str(self._render(rule["level"], v, text=True) or "critical").strip()
        if level not in LEVELS:
            level = "critical"
        reason = ""
        if not always:
            if rule["snooze"] and (m["snoozed"]):
                reason = "snoozed"
            elif self._snoozed(rule["id"]):
                reason = "snoozed"
            elif rule.get("quiet_when") and self._true(rule["quiet_when"], v):
                reason = "quiet"
        if level == "passive" and not reason:
            reason = "quiet"
        if level == "critical" and rule.get("soften_when") and self._true(rule["soften_when"], v):
            level = "time-sensitive"
        title = str(self._render(rule["title"], v, text=True))
        v["title"] = title
        self._event(rule, v, not reason, reason, level)
        if reason:
            return
        if rule["cooldown"]:
            self.d["last_sent"][key] = time.time()
            self._changed()
        message = str(self._render(rule["message"], v, text=True))
        camera = str(self._render(rule.get("camera"), v, text=True) or v["camera"]) if rule.get("camera") else v["camera"]
        buttons = rule["buttons"]
        if isinstance(buttons, str):
            buttons = self._render(buttons, v) or []
        actions: list[dict[str, Any]] = []
        for b in buttons if isinstance(buttons, list) else []:
            if b == "respond":   # first: what you'd do about a ring
                if self.s["respond_url"] and v["camera"] in doorbells(self.hass, self.devices()):
                    actions.insert(0, {"action": "URI", "title": "Respond", "uri": self.s["respond_url"]})
            elif b == "reset":
                actions.append({"action": ACTION_RESET, "title": "Reset away alert", "destructive": True})
            elif b == "its_me":
                actions.append({"action": ACTION_ITS_ME, "title": "It's me (15 min)"})
            elif b == "snooze":   # this rule for 5 min, 15 min, 1 hour (snooze_for)
                actions += [{"action": f"BESTNEST_SNOOZE_{rule['id']}_{m}M", "title": f"Snooze {_dur(m)}"}
                            for m in rule["snooze_for"]]
        have = {a["action"] for a in actions}
        actions += [{"action": f"BESTNEST_SNOOZE_{rule['id']}_{h}H", "title": f"Snooze {_dur(h * 60)}"}
                    for h in rule["snooze_hours"] if f"BESTNEST_SNOOZE_{rule['id']}_{h * 60}M" not in have]
        stream = camera if not camera.startswith("camera.") else ""
        extra: dict[str, Any] = {"actions": actions}
        if tap := self.s["tap"].get(stream or v["camera"]):
            extra["url"] = tap
        if not camera:
            return
        if v["camera"] and not v["entity_id"]:
            now = time.time()
            self._tags = {k: t for k, t in self._tags.items() if now - t[0] < RING_REPLACES}
            prev = self._tags.get((rule["id"], v["camera"]))
            tag = prev[1] if prev and v["event"] == "ring" else f"bestnest_{rule['id']}_{v['camera']}_{int(now * 1000)}"
            self._tags[(rule["id"], v["camera"])] = (now, tag)
            extra["tag"] = tag
        await self.hass.services.async_call(DOMAIN, "send_alert", {
            "camera": camera, "title": title, "message": message,
            "notify": rule.get("notify") or self.s["notify"], "level": level, "seconds": self.s["seconds"],
            "describe": True, "verify": v["event"] == "person" and not v["entity_id"],   # and their switches
            **({"nest_media": v["nest_media"]} if v["nest_media"] else {}),
            "data": extra}, blocking=True)

    def _event(self, rule: dict, v: dict, sent: bool, reason: str, level: str) -> None:
        self.hass.bus.async_fire(EVENT_ALERTED, {
            "rule": rule["id"], "sent": sent, "reason": reason, "level": level, "camera": v["camera"],
            "camera_name": v["camera_name"], "kind": v["event"], "zone": v["zone"], "entity_id": v["entity_id"],
            "title": v.get("title", ""), "away": v.get("away"), "night": v.get("night")})


SNOOZE_SCHEMA = vol.Schema({vol.Optional("minutes", default=SNOOZE_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=0, max=1440)),
                            vol.Optional("rule", default=""): cv.string})


def async_setup_rule_services(hass: HomeAssistant) -> None:
    async def snooze(call: ServiceCall) -> None:
        sec: Security | None = hass.data[DOMAIN].get("security")
        if sec:
            sec.snooze(call.data["minutes"], call.data["rule"])

    async def reset(call: ServiceCall) -> None:
        sec: Security | None = hass.data[DOMAIN].get("security")
        if sec:
            await sec.reset()

    hass.services.async_register(DOMAIN, "snooze", snooze, schema=SNOOZE_SCHEMA)
    hass.services.async_register(DOMAIN, "reset", reset)
