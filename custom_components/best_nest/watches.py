"""Best Nest Camera AI watches (need an AI task in the options; each is off until set in the alert settings).

Package at the door (settings `package`: {camera, door?, notify, url?}):
- someone at that camera (a doorbell's person or ring event): the AI looks at Nest's own picture of the event and says
  whether it looks like a delivery; if so, 90 s later (the courier gone) one quick look at the porch: a package there
  -> binary_sensor.bestnest_package_at_the_door on and a quiet notification with the picture;
- while one is there: the next person at the door, or the `door` (a lock's binary sensor, on = unlocked, or a lock)
  opening, gets another look 90 s later; gone -> off (and if the door wasn't opened, "Package picked up");
- 30 minutes after sunset, still there -> a reminder.
Garage left open (settings `garage`: {camera, door, people?, notify, url?}): someone's phone leaves home while the
garage `door` is open and it's still open 2 minutes later -> a look inside the garage and a notification written by the
AI: who left, when, and which of the household's cars are still inside (option "Your cars"). Not sent if someone is
still home and a person is in the garage.
The pictures in these notifications: camera.bestnest_package_look / camera.bestnest_garage_look (the latest look).
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_sunset
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_AI_TASK, DOMAIN, EVENT_LOOK, ROOT

_LOGGER = logging.getLogger(__name__)
DELIVERY = ("This is the front doorbell camera's picture of its latest event ({what} at {when}). Answer only about "
            "deliveries: delivery = true if it looks like something is being delivered or was left: a person carrying, "
            "holding or setting down a box, bag, padded envelope or parcel, a courier (uniform, vest, scanner, a delivery "
            "van in view), or a package visible on the porch or by the door. Otherwise false.")
PORCH = ("This is the front doorbell camera now ({when}), looking down at the porch, the step and the front path. Is a "
         "package left there: a box, padded envelope, bag or parcel on the ground, the step or by the door? Ignore what "
         "belongs there (doormat, plants, decorations, furniture, a shoe rack). package = true or false; 'what' = up to "
         "8 words saying what and where, e.g. 'a brown box by the door' (empty if none).")
GARAGE = ("The garage camera, inside the garage, now ({when}). {who}'s phone left home at {left} and the big garage "
          "door has stayed open. {others}\nWrite 'message': the phone notification, at most 22 words, plain text: that "
          "{who} left at {left} and the garage is still open, then which of the household's cars are still inside, or "
          "that it looks empty, only from what the picture shows. {cars}'person_inside' = true if a person is visible in "
          "the garage. Never say who a person in the picture is.")
PORCH_STRUCTURE = {"package": {"selector": {"boolean": {}}, "required": True}, "what": {"selector": {"text": {}}}}
GARAGE_STRUCTURE = {"message": {"selector": {"text": {}}, "required": True}, "person_inside": {"selector": {"boolean": {}}}}
OPEN = ("on", "unlocked", "open")


# The package notes' buttons: look again then, and remind only if it's still there.
REMIND = {"BESTNEST_PACKAGE_REMIND_15": 15, "BESTNEST_PACKAGE_REMIND_60": 60}
REMIND_BUTTONS = [{"action": "BESTNEST_PACKAGE_REMIND_15", "title": "Remind me in 15 min"},
                  {"action": "BESTNEST_PACKAGE_REMIND_60", "title": "Remind me in 1 hour"}]


def _clock(t: float | None = None) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(t or time.time())).strftime("%I:%M %p").lstrip("0")


def _when(t: float | None) -> tuple[str, str]:
    """(day, clock): day is "" for today, else "yesterday", a weekday (this week) or "Dec 3" (older)."""
    when = dt_util.as_local(dt_util.utc_from_timestamp(t or time.time()))
    days = (dt_util.now().date() - when.date()).days
    clock = when.strftime("%I:%M %p").lstrip("0")
    day = "" if days <= 0 else "yesterday" if days == 1 else when.strftime("%A") if days < 7 else \
        f"{when.strftime('%b')} {when.day}"
    return day, clock


def _day(t: float | None) -> str:
    """When, with the day unless it was today: "12:19 PM", "yesterday 12:19 PM", "Thursday 12:19 PM", "Dec 3, 12:19 PM"."""
    day, clock = _when(t)
    return clock if not day else f"{day}, {clock}" if day[0].isdigit() or " " in day else f"{day} {clock}"


def _at(t: float | None) -> str:
    """The same as a phrase: "at 12:19 PM", "yesterday at 12:19 PM", "on Thursday at 12:19 PM", "on Dec 3 at 12:19 PM"."""
    day, clock = _when(t)
    return f"at {clock}" if not day else f"yesterday at {clock}" if day == "yesterday" else f"on {day} at {clock}"


class Watches:
    def __init__(self, hass: HomeAssistant, entry, settings: dict) -> None:
        self.hass = hass
        self.entry = entry
        self.pkg = settings.get("package") or {}
        self.gar = settings.get("garage") or {}
        self.store: Store[dict[str, Any]] = Store(hass, 1, "best_nest.watches")
        self.package: dict[str, Any] = {}          # {on, seen_at, what}
        self.look_file: dict[str, str] = {}       # watch -> its latest look file
        self._lock = asyncio.Lock()
        self._remind_later: Callable[[], None] | None = None   # a "Remind me" waiting
        self._garage_busy = False
        self._unsubs: list[Callable[[], None]] = []
        self._listeners: list[Callable[[], None]] = []

    @property
    def ai(self) -> str | None:
        return self.entry.options.get(CONF_AI_TASK)

    async def async_load(self) -> None:
        d = await self.store.async_load() or {}
        self.package, self.look_file = d.get("package", {}), d.get("looks", {})
        hass = self.hass
        if self.pkg.get("camera"):
            self._unsubs.append(hass.bus.async_listen("nest_event", self._on_nest))
            if self.pkg.get("door"):
                self._unsubs.append(async_track_state_change_event(hass, [self.pkg["door"]], self._on_front_door))
            self._unsubs.append(async_track_sunset(hass, self._on_dusk, timedelta(minutes=30)))
            self._unsubs.append(hass.bus.async_listen("mobile_app_notification_action", self._on_remind))
        if self.gar.get("door") and self.gar.get("camera"):
            people = self.gar.get("people") or [s.entity_id for s in hass.states.async_all("person")]
            self._unsubs.append(async_track_state_change_event(hass, people, self._on_person))

    def unload(self) -> None:
        if self._remind_later:
            self._remind_later()
            self._remind_later = None
        for u in self._unsubs:
            u()
        self._unsubs.clear()

    def add_listener(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn)

    def _changed(self) -> None:
        self.store.async_delay_save(lambda: {"package": self.package, "looks": self.look_file}, 2)
        for fn in list(self._listeners):
            fn()

    # ---- helpers ----
    def _snapshot_cam(self, stream: str) -> str | None:
        return er.async_get(self.hass).async_get_entity_id("camera", DOMAIN, f"{DOMAIN}_{stream}_snapshot")

    def _cars(self) -> str:
        tl = self.hass.data[DOMAIN].get("timeline")
        return tl._cars() if tl else ""

    async def _ask(self, task: str, prompt: str, structure: dict, media: str, mime: str) -> dict | None:
        if not self.ai:
            return None
        try:
            resp = await self.hass.services.async_call(
                "ai_task", "generate_data",
                {"task_name": task, "entity_id": self.ai, "instructions": prompt, "structure": structure,
                 "attachments": [{"media_content_id": media, "media_content_type": mime}]},
                blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Best Nest Camera %s failed: %s", task, err)
            return None
        d = (resp or {}).get("data") if isinstance(resp, dict) else None
        return d if isinstance(d, dict) else None

    async def _look(self, watch: str, stream: str, task: str, prompt: str, structure: dict) -> dict | None:
        """A 3-second look of the camera now (the whole picture, a yellow box on what moved) and the AI's answer."""
        name = "aw" + secrets.token_hex(8)
        fut: asyncio.Future = self.hass.loop.create_future()

        @callback
        def ready(ev: Event) -> None:
            if ev.data.get("name") == name and not fut.done():
                fut.set_result(ev.data)
        unsub = self.hass.bus.async_listen(EVENT_LOOK, ready)
        try:
            await self.hass.services.async_call(DOMAIN, "quick_look", {"camera": stream, "name": name, "seconds": 3,
                                                                       "follow": False}, blocking=True)
            done = await asyncio.wait_for(fut, 90)
        except (TimeoutError, asyncio.TimeoutError):
            return None
        finally:
            unsub()
        if not done.get("ok", True):
            return None
        self.look_file[watch] = f"{name}.webp"
        self._changed()
        return await self._ask(task, prompt, structure, f"media-source://media_source/local/{ROOT}/.looks/{name}.webp",
                               "image/webp")

    async def _note(self, cfg: dict, title: str, message: str, picture: str, level: str, tag: str,
                    buttons: list | None = None) -> None:
        data = {"entity_id": picture, "tag": tag, "push": {"interruption-level": level},
                **({"url": cfg["url"]} if cfg.get("url") else {}), **({"actions": buttons} if buttons else {})}
        for t in cfg.get("notify") or []:
            domain, _, svc = t.partition(".")
            try:
                await self.hass.services.async_call(domain, svc, {"title": title, "message": message, "data": data},
                                                    blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Best Nest Camera watch: %s failed: %s", t, err)

    # ---- package at the door ----
    @callback
    def _on_nest(self, event: Event) -> None:
        data = event.data
        if data.get("type") not in ("camera_person", "doorbell_chime") or data.get("fast"):
            return
        if not data.get("attachment"):        # the event's picture is needed
            return
        stream = self.pkg["camera"]
        if self.hass.data[DOMAIN].get("devices", {}).get(stream) != data.get("device_id"):
            return
        what = "a ring" if data.get("type") == "doorbell_chime" else "a person seen"
        self.hass.async_create_background_task(self._person(what), "best_nest package watch")

    @callback
    def _on_front_door(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if new and old and new.state in OPEN and old.state not in OPEN and self.package.get("on"):
            self.hass.async_create_background_task(self._recheck("door"), "best_nest package watch")

    @callback
    def _on_dusk(self) -> None:
        if self.package.get("on"):
            self.hass.async_create_background_task(self._recheck("dusk"), "best_nest package watch")

    async def _person(self, what: str) -> None:
        async with self._lock:
            if self.package.get("on"):
                await self._recheck("person")
                return
            stream = self.pkg["camera"]
            snap = self._snapshot_cam(stream)
            # Nest's picture of this event is saved a few seconds after the event
            for _ in range(60):
                st = self.hass.states.get(snap) if snap else None
                t = st.attributes.get("event_time") if st else None
                if isinstance(t, (int, float)) and time.time() - t < 120:
                    break
                await asyncio.sleep(1)
            else:
                return
            await asyncio.sleep(2)
            first = await self._ask("Delivery?", DELIVERY.format(what=what, when=_clock()),
                                    {"delivery": {"selector": {"boolean": {}}, "required": True}},
                                    f"media-source://camera/{snap}", "image/jpeg")
            if not (first and str(first.get("delivery")).lower() == "true"):
                return
            await asyncio.sleep(90)
            porch = await self._look("package", stream, "Package check", PORCH.format(when=_clock()), PORCH_STRUCTURE)
            if porch and str(porch.get("package")).lower() == "true":
                w = str(porch.get("what") or "").strip()
                self.package = {"on": True, "seen_at": time.time(), "what": w}
                self._changed()
                await self._note(self.pkg, "\U0001F4E6 Package at the front door",
                                 f"{(w[:1].upper() + w[1:]) if w else 'A package'}, left at {_clock()}.",
                                 "camera.bestnest_package_look", "passive", "package_watch", REMIND_BUTTONS)

    @callback
    def _on_remind(self, event: Event) -> None:
        """"Remind me in 15 min / 1 hour" on a package note: look at the porch again then (the latest tap counts)."""
        minutes = REMIND.get(str(event.data.get("action") or ""))
        if not minutes or not self.package.get("on"):
            return
        if self._remind_later:
            self._remind_later()

        @callback
        def later(_now) -> None:
            self._remind_later = None
            self.hass.async_create_background_task(self._recheck("remind"), "best_nest package reminder")
        self._remind_later = async_call_later(self.hass, minutes * 60, later)

    async def _recheck(self, why: str) -> None:
        if why != "person":
            async with self._lock:
                await self._recheck_now(why)
        else:
            await self._recheck_now(why)

    async def _recheck_now(self, why: str) -> None:
        if not self.package.get("on"):
            return
        if why != "remind":
            await asyncio.sleep(90)   # (a courier or a visitor gone first)
        porch = await self._look("package", self.pkg["camera"], "Package check", PORCH.format(when=_clock()), PORCH_STRUCTURE)
        if not porch:
            return
        w = str(porch.get("what") or "").strip()
        seen = self.package.get("seen_at")
        if str(porch.get("package")).lower() != "true":
            # The door opened since the package was seen (or is open): someone at home took it in.
            door = self.hass.states.get(self.pkg.get("door") or "")
            taken_in = bool(door) and (door.state in OPEN or door.last_changed.timestamp() > (self.package.get("seen_at") or 0))
            self.package = {"on": False}
            self._changed()
            if why == "person" and not taken_in:
                await self._note(self.pkg, "\U0001F4E6 Package picked up",
                                 f"The package left at the front door {_at(seen)} is gone; someone was at the door at {_clock()}.",
                                 self._snapshot_cam(self.pkg["camera"]) or "", "passive", "package_watch")
            elif why == "remind":
                await self._note(self.pkg, "\U0001F4E6 Package no longer at the front door",
                                 f"The package left {_at(seen)} isn't there any more"
                                 f"{' (the front door was opened)' if taken_in else ''}.",
                                 "camera.bestnest_package_look", "passive", "package_watch")
        elif why in ("dusk", "remind"):
            await self._note(self.pkg, "\U0001F4E6 Package still at the front door",
                             f"{(w[:1].upper() + w[1:]) if w else 'A package'}, there since {_day(seen)}.",
                             "camera.bestnest_package_look", "active", "package_watch", REMIND_BUTTONS)

    # ---- garage left open ----
    @callback
    def _on_person(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if not new or not old or old.state != "home" or new.state in ("home", "unavailable", "unknown"):
            return
        if self._garage_busy or not self.hass.states.is_state(self.gar["door"], "on"):
            return
        self.hass.async_create_background_task(self._garage(new.name), "best_nest garage watch")

    async def _garage(self, who: str) -> None:
        self._garage_busy = True
        try:
            left = _clock()
            door = self.gar["door"]
            for _ in range(120):
                await asyncio.sleep(1)
                if not self.hass.states.is_state(door, "on"):
                    return
            people = self.gar.get("people") or [s.entity_id for s in self.hass.states.async_all("person")]
            home = [self.hass.states.get(p).name for p in people if self.hass.states.is_state(p, "home")]
            others = (" and ".join(home) + (" is" if len(home) == 1 else " are") + " still home.") if home else "Nobody else is home."
            ans = await self._look("garage", self.gar["camera"], "Garage left open",
                                   GARAGE.format(when=_clock(), who=who, left=left, others=others, cars=self._cars()),
                                   GARAGE_STRUCTURE)
            message = str((ans or {}).get("message") or "").strip() or f"{who} left at {left} and the garage door is still open."
            inside = str((ans or {}).get("person_inside")).lower() == "true"
            if (inside and home) or not self.hass.states.is_state(door, "on"):
                return
            picture = "camera.bestnest_garage_look" if ans else (self._snapshot_cam(self.gar["camera"]) or "")
            await self._note(self.gar, "\U0001F697 Garage still open", message, picture, "time-sensitive", "garage_left_open")
        finally:
            self._garage_busy = False
