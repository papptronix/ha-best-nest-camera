"""Best Nest Camera AI watches (need an AI task in the options; each is off until set in the alert settings).

Package at the door (settings `package`: {camera, door?, notify, url?, every?}):
- every look at the porch is held against the one before it (both pictures go to the AI): what is new is a package of its
  own, also beside one that already lies there. It gets a note and a mark on the timeline (timeline.py `package`);
- someone at that camera (a doorbell's person or ring event): the AI looks at Nest's own picture of the event and says
  whether it looks like a delivery; if so, 90 s later (the courier gone) one quick look at the porch: a package there
  -> binary_sensor.bestnest_package_at_the_door on and a quiet notification with the picture;
- `every` (minutes, 0 = never): while nobody is home the porch is never left unseen for longer than this by daylight, and
  for `every_night` after dark. Nest does not report everyone (a courier behind a large box was nobody to it): what came
  is then found by the look, with the time of the look before as the earliest it can have come. Counted from the last look
  that was answered for, so it also catches up by itself: right after Home Assistant or the internet was away, and after a
  look that failed;
- a look on which nothing changed is found out here (compare.py) and costs no question to the AI;
- while one is there: the next person at the door, or the `door` (a lock's binary sensor, on = unlocked, or a lock)
  opening, gets another look 90 s later; gone -> off (and if the door wasn't opened, "Package picked up");
- with `every` set it is also looked for again by itself while it lies there, whoever is home (GONE): Nest does not report
  everyone, a door that stood unlocked says nothing when it opens, and a sensor can miss it;
- 30 minutes after sunset, still there -> a reminder.
Garage left open (settings `garage`: {camera, door, people?, notify, url?}): someone's phone leaves home while the
garage `door` is open and it's still open 2 minutes later -> a look inside the garage and a notification written by the
AI: who left, when, and which of the household's cars are still inside (option "Your cars"). Not sent if someone is
still home and a person is in the garage.
The pictures in these notifications: camera.bestnest_package_look / camera.bestnest_garage_look (the latest look).
"""
from __future__ import annotations

import asyncio
import re
import logging
import os
import secrets
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_sunset, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .compare import SAME, differs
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
# The same question with the look before it: what is new is told from two pictures, not from a count (on two weeks of
# real looks, by day and by night, "new" was right every time, and the count was not).
PORCH_PAIR = ("Two pictures of the same front porch from the same doorbell camera: the first from {before}, the second from "
              "now ({when}). Packages are boxes, padded envelopes, bags and parcels that were left on the ground, the step, "
              "by the wall or by the door. Not what belongs there: the doormat, plants, decorations, furniture, a shoe rack. "
              "Look at the whole porch in the second picture, also behind and beside other packages and at the edges.\n"
              "'packages' = how many packages lie there in the second picture (0 if none). 'new' = how many of those were "
              "not there in the first picture. Light and colours differ between day and night: the same package in other "
              "light, or moved a little, is not new. 'what' = up to 8 words naming the new package and where it is, the "
              "largest first, e.g. 'a large brown box by the pillar'; if none is new, the same for what is there; empty if "
              "there is none.")
_COUNT = {"selector": {"number": {"min": 0, "max": 20, "mode": "box"}}, "required": True}
PAIR_STRUCTURE = {"packages": _COUNT, "new": _COUNT, "what": {"selector": {"text": {}}}}
TICK = timedelta(minutes=1)   # how often it is asked whether a look is due
# s: while a package lies there the porch is looked at again after a third of the time it has been there, but not sooner than
# the first and not later than the second: most are taken in within minutes, and one left until the evening can wait.
GONE = (180, 1800)
RETRY = 600             # s: a look that failed is tried again after this, then after twice as long, ...
KNOWN_FOR = 18 * 3600   # s: a look before this one older than that says nothing about when a package came
PORCH_STRUCTURE = {"package": {"selector": {"boolean": {}}, "required": True}, "what": {"selector": {"text": {}}}}
GARAGE_STRUCTURE = {"message": {"selector": {"text": {}}, "required": True}, "person_inside": {"selector": {"boolean": {}}}}
OPEN = ("on", "unlocked", "open")


# The notes' snooze buttons: each mutes that watch's notes (package / garage) for that long.
WATCH_SNOOZE = re.compile(r"^BESTNEST_WATCH_SNOOZE_(package|garage)_(\d+)M$")
SNOOZE_FOR = (5, 15, 60)


def _snooze_buttons(watch: str) -> list[dict[str, str]]:
    return [{"action": f"BESTNEST_WATCH_SNOOZE_{watch}_{m}M", "title": f"Snooze {m} min" if m < 60 else "Snooze 1 hour"}
            for m in SNOOZE_FOR]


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
        self.package: dict[str, Any] = {}          # {on, seen_at (the newest), what (the newest), since (the first)}
        self.base: str | None = None              # the porch as the AI last answered for it: the look the next is held against
        self.near: str | None = None              # the newest look known to show the same as that one
        self.looked: float = 0                    # when that was
        self._failed, self._tried = 0, 0.0        # looks that failed since, and when the last one was tried
        self.look_file: dict[str, str] = {}       # watch -> its latest look file
        self.snoozed: dict[str, float] = {}       # watch -> its notes muted until (epoch)
        self._lock = asyncio.Lock()
        self._garage_busy = False
        self._unsubs: list[Callable[[], None]] = []
        self._listeners: list[Callable[[], None]] = []

    @property
    def ai(self) -> str | None:
        return self.entry.options.get(CONF_AI_TASK)

    async def async_load(self) -> None:
        d = await self.store.async_load() or {}
        self.package, self.look_file = d.get("package", {}), d.get("looks", {})
        self.snoozed = d.get("snoozed", {})
        self.base = d.get("base") or self.look_file.get("package")
        self.near, self.looked = d.get("near") or self.base, d.get("looked", 0)
        hass = self.hass
        self._unsubs.append(hass.bus.async_listen("mobile_app_notification_action", self._on_snooze))
        if self.pkg.get("camera"):
            self._unsubs.append(hass.bus.async_listen("nest_event", self._on_nest))
            if self.pkg.get("door"):
                self._unsubs.append(async_track_state_change_event(hass, [self.pkg["door"]], self._on_front_door))
            self._unsubs.append(async_track_sunset(hass, self._on_dusk, timedelta(minutes=30)))
            if self.pkg.get("every"):
                self._unsubs.append(async_track_time_interval(hass, self._on_time, TICK))
        if self.gar.get("door") and self.gar.get("camera"):
            people = self.gar.get("people") or [s.entity_id for s in hass.states.async_all("person")]
            self._unsubs.append(async_track_state_change_event(hass, people, self._on_person))

    def unload(self) -> None:
        for u in self._unsubs:
            u()
        self._unsubs.clear()

    def add_listener(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn)

    def _changed(self) -> None:
        self.store.async_delay_save(lambda: {"package": self.package, "looks": self.look_file, "snoozed": self.snoozed,
                                             "base": self.base, "near": self.near, "looked": self.looked}, 2)
        for fn in list(self._listeners):
            fn()

    # ---- helpers ----
    def _snapshot_cam(self, stream: str) -> str | None:
        return er.async_get(self.hass).async_get_entity_id("camera", DOMAIN, f"{DOMAIN}_{stream}_snapshot")

    def _cars(self) -> str:
        tl = self.hass.data[DOMAIN].get("timeline")
        return tl._cars() if tl else ""

    async def _ask(self, task: str, prompt: str, structure: dict, media: str | list[str], mime: str) -> dict | None:
        if not self.ai:
            return None
        try:
            resp = await self.hass.services.async_call(
                "ai_task", "generate_data",
                {"task_name": task, "entity_id": self.ai, "instructions": prompt, "structure": structure,
                 "attachments": [{"media_content_id": m, "media_content_type": mime}
                                 for m in ([media] if isinstance(media, str) else media)]},
                blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Best Nest Camera %s failed: %s", task, err)
            return None
        d = (resp or {}).get("data") if isinstance(resp, dict) else None
        return d if isinstance(d, dict) else None

    async def _take(self, watch: str, stream: str) -> str | None:
        """A 3-second look of the camera now (the whole picture, a yellow box on what moved): its file."""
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
        return f"{name}.webp"

    async def _look(self, watch: str, stream: str, task: str, prompt: str, structure: dict) -> dict | None:
        """A look of the camera now, and the AI's answer."""
        name = await self._take(watch, stream)
        return await self._ask_looks(task, prompt, structure, name) if name else None

    async def _ask_looks(self, task: str, prompt: str, structure: dict, *looks: str) -> dict | None:
        return await self._ask(task, prompt, structure, [f"media-source://media_source/local/{ROOT}/.looks/{f}" for f in looks],
                               "image/webp")

    def _path(self, look: str) -> str:
        return os.path.join(self.hass.config.media_dirs.get("local") or "/media", ROOT, ".looks", look)

    async def _note(self, cfg: dict, title: str, message: str, picture: str, level: str, tag: str) -> None:
        watch = "package" if cfg is self.pkg else "garage"
        if self.snoozed.get(watch, 0) > time.time():
            _LOGGER.info("Best Nest Camera watch: %s note not sent (snoozed): %s", watch, title)
            return
        data = {"entity_id": picture, "tag": tag, "push": {"interruption-level": level},
                **({"url": cfg["url"]} if cfg.get("url") else {}), "actions": _snooze_buttons(watch)}
        for t in cfg.get("notify") or []:
            domain, _, svc = t.partition(".")
            try:
                await self.hass.services.async_call(domain, svc, {"title": title, "message": message, "data": data},
                                                    blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Best Nest Camera watch: %s failed: %s", t, err)

    @callback
    def _on_snooze(self, event: Event) -> None:
        """"Snooze 5 min / 15 min / 1 hour" on a package or garage note: that watch's notes are muted that long."""
        m = WATCH_SNOOZE.match(str(event.data.get("action") or ""))
        if m:
            self.snoozed[m.group(1)] = time.time() + int(m.group(2)) * 60
            self._changed()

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
        self.hass.async_create_background_task(self._person(what, time.time()), "best_nest package watch")

    @callback
    def _on_front_door(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if new and old and new.state in OPEN and old.state not in OPEN and self.package.get("on"):
            self.hass.async_create_background_task(self._later("door"), "best_nest package watch")

    def _away(self) -> bool:
        sec = self.hass.data[DOMAIN].get("security")
        return bool(sec and sec.modes()["away"])

    @callback
    def _on_dusk(self) -> None:
        if self.package.get("on") or (self.pkg.get("every") and self._away()):
            self.hass.async_create_background_task(self._later("dusk"), "best_nest package watch")

    @callback
    def _on_time(self, *_: Any) -> None:
        """While nobody is home the porch is looked at when it was not for a while: what came without Nest saying a word.
        While a package lies there: whether it still does, also with somebody home."""
        away, there = self._away(), bool(self.package.get("on"))
        if self._lock.locked() or not (away or there):
            return
        night, now = not self.hass.states.is_state("sun.sun", "above_horizon"), time.time()
        every = 60 * (self.pkg.get("every_night", 120) if night else self.pkg["every"]) if away else 0
        if there:
            gone = min(max((now - (self.package.get("seen_at") or 0)) / 3, GONE[0]), GONE[1])
            every = min(every or gone, gone)
        # (after a look that failed: soon again, and less and less often, but never less often than the looks themselves)
        due = self._tried + min(every, RETRY * 2 ** (self._failed - 1)) if self._failed else self.looked + every
        if every and now >= due:
            self.hass.async_create_background_task(self._later("time", 0), "best_nest package watch")

    async def _person(self, what: str, at: float) -> None:
        async with self._lock:
            if not self.package.get("on"):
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
            await asyncio.sleep(90)   # (the courier gone)
            await self._check("person", at)

    async def _later(self, why: str, wait: float = 90) -> None:
        async with self._lock:
            if why == "door" and not self.package.get("on"):
                return
            await asyncio.sleep(wait)
            await self._check(why)

    async def _porch(self) -> dict | None:
        """The porch now: {there, new, what, after (when it was last looked at: what is new came since)}; None: no answer."""
        def taken_at(look: str | None) -> float | None:
            try:
                return os.path.getmtime(self._path(look)) if look else None
            except OSError:   # (looks are kept two weeks)
                return None
        self._tried = time.time()
        self._failed += 1   # (until it is answered for)
        run = self.hass.async_add_executor_job
        near, before = self.near, self.base
        seen, taken = await run(taken_at, near), await run(taken_at, before)
        after = max((t for t in (seen, taken, self.looked) if t), default=None)
        name = await self._take("package", self.pkg["camera"])
        if not name:
            return None   # (the next look is held against the same pictures: nothing is missed)
        change = await run(differs, self._path(near), self._path(name)) if seen else None
        if change is not None and change < SAME:
            _LOGGER.debug("Best Nest Camera package watch: nothing changed (%.2f)", change)
            # The AI goes on being shown the last look it answered for: should this have been wrong, it still finds out.
            self.near, self.looked, self._failed = name, time.time(), 0
            self._changed()
            if near != before:   # (one of many that show the same: not kept)
                await run(self._forget, near)
            return {"there": bool(self.package.get("on")), "new": False, "what": self.package.get("what") or "", "after": after}
        if taken:
            d = await self._ask_looks("Package check", PORCH_PAIR.format(before=_day(taken), when=_clock()), PAIR_STRUCTURE,
                                      before, name)
        else:
            d = await self._ask_looks("Package check", PORCH.format(when=_clock()), PORCH_STRUCTURE, name)
        if not d:
            return None

        def count(k: str) -> int:
            try:
                return int(float(d.get(k) or 0))
            except (TypeError, ValueError):
                return 0
        there = count("packages") > 0 if taken else str(d.get("package")).lower() == "true"
        self.base = self.near = name
        self.looked, self._failed = time.time(), 0
        self._changed()
        return {"there": there, "new": there and (not self.package.get("on") or count("new") > 0),
                "what": str(d.get("what") or "").strip(),
                "after": after if after and time.time() - after < KNOWN_FOR else None}

    def _forget(self, look: str) -> None:
        try:
            os.remove(self._path(look))
        except OSError:
            pass

    async def _check(self, why: str, at: float | None = None) -> None:
        """Look at the porch and say what changed. at: when somebody was at the door, for a look because of them."""
        porch = await self._porch()
        if not porch:
            return
        w, was, now = porch["what"], dict(self.package), time.time()
        w = w[:1].upper() + w[1:]
        if porch["new"]:
            after = None if at else porch["after"]
            self.package = {"on": True, "seen_at": now, "what": porch["what"],
                            "since": (was.get("since") or was.get("seen_at") or now) if was.get("on") else now}
            self._changed()
            if tl := self.hass.data[DOMAIN].get("timeline"):
                tl.package(self.pkg["camera"], at or now, w, (self.base or "").removesuffix(".webp"), after)
            came = f"left at {_clock(at)}" if at else f"came between {_day(after)} and {_clock()}" if after else f"seen at {_clock()}"
            await self._note(self.pkg, "\U0001F4E6 Another package at the front door" if was.get("on") else
                             "\U0001F4E6 Package at the front door", f"{w or 'A package'}, {came}.",
                             "camera.bestnest_package_look", "active" if why == "dusk" else "passive", "package_watch")
        elif not was.get("on"):
            return
        elif not porch["there"]:
            # The door opened since the package was seen (or is open): someone at home took it in.
            door = self.hass.states.get(self.pkg.get("door") or "")
            taken_in = bool(door) and (door.state in OPEN or door.last_changed.timestamp() > (was.get("seen_at") or 0))
            self.package = {"on": False}
            self._changed()
            # (found by a look of its own while somebody is home: they have it)
            if not taken_in and (why == "person" or why == "time" and self._away()):
                who = f"someone was at the door at {_clock(at)}" if at else f"it was gone at {_clock()}"
                await self._note(self.pkg, "\U0001F4E6 Package picked up",
                                 f"The package left at the front door {_at(was.get('seen_at'))} is gone; {who}.",
                                 self._snapshot_cam(self.pkg["camera"]) or "", "passive", "package_watch")
        elif why == "dusk":
            await self._note(self.pkg, "\U0001F4E6 Package still at the front door",
                             f"{w or 'A package'}, there since {_day(was.get('since') or was.get('seen_at'))}.",
                             "camera.bestnest_package_look", "active", "package_watch")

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
