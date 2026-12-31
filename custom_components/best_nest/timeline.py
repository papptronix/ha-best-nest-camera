"""Best Nest Camera timeline: what the cameras (and doors) saw while you were away or asleep, newest first.

Entries come from three places:
- Recordings (the add-on's `bestnest_update`: an event's thumbnail <HHMMSS>.<stream>.<kinds>.<zones>.<late>.<length>.
  <m1|m0>.jpg arriving). A recording of an event that already has an entry is added to that entry; otherwise it gets
  its own entry only if it counts as a Nest event would (a ring, a door, or a zone that counts): a person on the street
  stays on the history page only.
- Nest events while watching (away, or night: the alert settings' modes): a person or a ring in a zone that counts
  (the settings' `zones`) gets an entry at once with a quick look: 3 seconds of the camera, zoomed in on what moved
  and following it (a doorbell's own Nest picture of the event when it has one). A person outside those zones (the
  street, the neighbour's side) gets no entry, only a look kept 30 minutes (`looks`, for maps and plans); with the
  setting `passers: false` not even that, and they are never that camera's last person.
- Doors (the settings' `doors`: {entity: {name, on, off, cameras}}) opened / unlocked / closed / locked while watching,
  with a quick look of their camera when they open.
- The package watch (watches.py): a package that was not there before is noted on the entry of whoever brought it (kind
  "package" added, `package` = what it is); one that nobody was seen bringing gets an entry of its own, with the look it was
  found in and `after`: when the porch was last seen without it.
Every person look also becomes that camera's last person (`last_person` {stream: {t, z, f}}, and
camera.bestnest_<stream>_last_person), kept until someone gets home, "Mark as seen", or a night starts with people home.
With an AI task chosen in the options, entries with a picture get a short caption (no names for people; the
household's cars by their owner's name with the option "Your cars"). Events: `bestnest_timeline_entry` for each new
entry, `bestnest_timeline_caption` {look, caption}. Kept in .storage (best_nest.timeline).
"""
from __future__ import annotations

import logging
import re
import secrets
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_CARS, DOMAIN, EVENT_LOOK, EVENT_UPDATE, ROOT
from .search import get_search

_LOGGER = logging.getLogger(__name__)
FILE_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})\.([a-z0-9_]+)\.([a-z,]+)\.([A-Za-z0-9,-]+)\.(\d+)\.(\d+)\.(m[01])\.jpg$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
KEEP = 100
KINDS = {"camera_person": "person", "doorbell_chime": "ring"}
CAPTION_KINDS = {"person", "ring", "open", "unlock"}
LOOK_SECONDS = 3
LOOK_REPEAT = 60        # s: a camera with a look this recent gets no new one for its own event
STREET_REPEAT = 180     # s: at most one street look per camera
LOOKS_KEEP = 1800       # s: street looks kept
ENTRY_REPEAT = 180      # s: the same camera + kind + zone isn't noted again
MERGE_BEFORE, MERGE_AFTER = 30, 120   # s: a recording joins the entry of an event this close
SEEN_KEEP = 600
TITLES = {"person": "Person seen", "ring": "Doorbell", "motion": "Motion", "sound": "Sound", "open": "Opened",
          "unlock": "Unlocked", "close": "Closed", "lock": "Locked", "package": "Package"}
# The camera's own label is only what set the entry off, and Nest is often wrong indoors at night: a blanket on a
# sofa in night vision came back as "Person lying on the couch" two nights running (owner 2026-12-08). So: a person
# only when one is plainly there.
PROMPT = ("A home camera's picture for a 'what happened while we were away' timeline entry. The camera flagged "
          "\"{text}\" at {when}, but its label is often wrong, most of all indoors and in night vision. In at most 8 "
          "words, say what the picture actually shows that matters: who or what (a delivery driver leaving a box, "
          "someone walking a dog past, a cat, a car pulling in, headlights), never the camera or the picture itself. "
          "Only mention a person you can plainly see (a head, arms or legs, a body); blankets, pillows, coats or "
          "shadows on furniture are not people. In night vision a draped blanket or cushions on a sofa or bed often look "
          "like someone lying down, its folds like legs or feet: treat such a shape as a blanket unless a head or face "
          "is unmistakable. If nobody is plainly there, "
          "say 'No one visible'. The picture may be "
          "zoomed in on what moved. Never guess who a person is. {cars}Sentence case, no full stop. Reply with the "
          "caption only.")


def slug(z: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", z).strip("-")[:40]


class Timeline:
    def __init__(self, hass: HomeAssistant, ai_task: str | None, cameras: Callable[[], dict[str, str]],
                 entry_options: dict | None = None) -> None:
        self.hass = hass
        self.ai_task = ai_task
        self.cameras = cameras  # stream -> camera name (the add-on's .cameras.json, via __init__)
        self.options = entry_options or {}
        self.store: Store[dict[str, Any]] = Store(hass, 1, "best_nest.timeline")
        self.entries: list[dict[str, Any]] = []
        self.looks: list[dict[str, Any]] = []
        self.last_person: dict[str, dict[str, Any]] = {}
        self.seen_at: float = 0
        self._pending: dict[str, dict[str, Any]] = {}   # look name -> what it's for
        self._zone_names: dict[str, str] = {}   # zone slug -> Nest's zone name (the add-on's .zones.json)
        self._seen_ids: dict[str, float] = {}
        self._night = False
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []

    @property
    def _sec(self):
        return self.hass.data[DOMAIN].get("security")

    async def async_load(self) -> None:
        data = await self.store.async_load() or {}
        self.entries = data.get("entries", [])
        self.seen_at = data.get("seen_at", 0)
        self.looks = data.get("looks", [])
        self.last_person = data.get("last_person", {})
        hass = self.hass
        await self._load_zone_names()
        # Recording-only entries from before recordings followed the zone rule (a person on the street): dropped;
        # the ones that stay get their text.
        kept = [e for e in self.entries if e.get("text") or not e.get("b") or self._counts(e["s"], e["k"], e.get("z", "-"))]
        filled = 0
        for e in kept:
            if not e.get("text") and e.get("b"):
                e["text"] = self._rec_text(e["k"], e.get("z", "-"))
                filled += 1
        if filled or len(kept) != len(self.entries):
            _LOGGER.info("Best Nest Camera timeline: %d recording entries outside the zones that count removed, %d "
                         "given their text", len(self.entries) - len(kept), filled)
            self.entries = kept
            self._changed()
        self._unsubs += [hass.bus.async_listen(EVENT_UPDATE, self._on_update),
                         hass.bus.async_listen("nest_event", self._on_nest),
                         hass.bus.async_listen(EVENT_LOOK, self._on_look)]
        sec = self._sec
        if sec:
            doors = list(sec.s.get("doors", {}))
            if doors:
                self._unsubs.append(async_track_state_change_event(hass, doors, self._on_door))
            self._unsubs.append(async_track_state_change_event(hass, [sec.s["presence"]], self._on_presence))
            self._night = sec.modes()["night"]
        self._unsubs.append(async_track_time_interval(hass, self._tick, timedelta(minutes=1)))

    def unload(self) -> None:
        for u in self._unsubs:
            u()
        self._unsubs.clear()

    @callback
    def add_listener(self, fn: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn)

    def _changed(self) -> None:
        self.store.async_delay_save(lambda: {"entries": self.entries, "seen_at": self.seen_at, "looks": self.looks,
                                             "last_person": self.last_person}, 5)
        for fn in list(self._listeners):
            fn()

    @property
    def unseen(self) -> int:
        return sum(1 for e in self.entries if e["t"] > self.seen_at)

    @callback
    def mark_seen(self) -> None:
        self.seen_at = dt_util.utcnow().timestamp()
        self.last_person = {}
        self._changed()

    # ---- when ----
    def _watching(self) -> bool:
        sec = self._sec
        if not sec:
            return False
        m = sec.modes()
        return m["away"] or m["night"]

    @callback
    def _on_presence(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        try:
            if int(float(old.state)) == 0 and int(float(new.state)) > 0 and self.last_person:   # someone got home
                self.last_person = {}
                self._changed()
        except (AttributeError, TypeError, ValueError):
            pass

    @callback
    def _tick(self, *_: Any) -> None:
        sec = self._sec
        now = time.time()
        if self.looks and any(now - l["t"] > LOOKS_KEEP for l in self.looks):
            self.looks = [l for l in self.looks if now - l["t"] <= LOOKS_KEEP]
            self._changed()
        if not sec:
            return
        m = sec.modes()
        if m["night"] and not self._night and m["home"] and self.last_person:   # a new night with people home
            self.last_person = {}
            self._changed()
        self._night = m["night"]

    # ---- entries ----
    def _add(self, entry: dict[str, Any]) -> None:
        self.entries.insert(0, entry)
        self.entries.sort(key=lambda e: e["t"], reverse=True)
        del self.entries[KEEP:]
        self._changed()
        self.hass.bus.async_fire("bestnest_timeline_entry", {
            k: entry.get(k) for k in ("t", "s", "k", "z", "zone", "look", "text", "entity_id")} | {
            "camera_name": (self.hass.data[DOMAIN].get("cameras", {}).get(entry["s"]) or entry["s"]) if entry.get("s") else ""})

    def _quick_look(self, stream: str, purpose: dict[str, Any], nest_media: str = "") -> str:
        name = "bn" + secrets.token_hex(8)
        self._pending[name] = {**purpose, "s": stream, "t": time.time()}
        data: dict[str, Any] = {"camera": stream, "name": name, "seconds": LOOK_SECONDS, "follow": True}
        if nest_media:
            data["nest_media"] = nest_media
        self.hass.async_create_task(self.hass.services.async_call(DOMAIN, "quick_look", data, blocking=False))
        return name

    def _recent_look(self, stream: str, within: float) -> bool:
        now = time.time()
        return any(e.get("look") and e["s"] == stream and now - e["t"] < within for e in self.entries[:20]) or \
            any(p["s"] == stream and now - p["t"] < within for p in self._pending.values())

    @callback
    def _on_nest(self, event: Event) -> None:
        data = event.data
        kind = KINDS.get(str(data.get("type")))
        sec = self._sec
        if not kind or not sec or data.get("fast"):   # a quick copy of an event (no Nest media yet): the original follows
            return
        dev = data.get("device_id")
        stream = next((s for s, d in self.hass.data[DOMAIN].get("devices", {}).items() if d == dev), None)
        if not stream or not self._watching():
            return
        now = time.time()
        self._seen_ids = {k: t for k, t in self._seen_ids.items() if now - t < SEEN_KEEP}
        nid = str(data.get("nest_event_id") or "")
        if nid:
            if nid in self._seen_ids:
                return
            self._seen_ids[nid] = now
        zones = [z for z in (data.get("zones") or []) if isinstance(z, str) and z]
        broad = re.compile(sec.s["broad_zones"])
        zone = next((z for z in zones if not broad.search(z)), None) or (zones[0] if zones else "") \
            or (sec.s["default_zone"].get(stream, "") if kind != "ring" else "")
        want = sec.s.get("zones", {}).get(stream)
        counts = kind == "ring" or not want or (any(not broad.search(z) for z in zones) if "*" in want
                                                 else any(z in want for z in zones))
        if not counts:
            # Outside the zones that count: a look for maps and plans only, or nothing (the setting `passers`).
            if kind == "person" and sec.s.get("passers", True) and not any(l["s"] == stream and now - l["t"] < STREET_REPEAT for l in self.looks) \
                    and not self._recent_look(stream, LOOK_REPEAT):
                name = self._quick_look(stream, {"person": True, "z": zone})
                self.looks.insert(0, {"t": now, "s": stream, "n": name, "z": zone})
                del self.looks[20:]
                self._changed()
            return
        if any(e["s"] == stream and kind in e["k"] and e.get("zone", "") == zone and now - e["t"] < ENTRY_REPEAT
               for e in self.entries[:20]):
            return
        att = data.get("attachment") if isinstance(data.get("attachment"), dict) else {}
        media = str(att.get("image") or att.get("video") or "") if att.get("video") else ""
        ts = dt_util.parse_datetime(str(data.get("timestamp") or ""))
        t_ev = ts.timestamp() if ts and abs(ts.timestamp() - now) < 300 else now   # when it happened (Nest's events can arrive late)
        entry: dict[str, Any] = {"t": t_ev, "d": None, "b": None, "s": stream, "k": [kind], "z": slug(zone) if zone else "-",
                                 "zone": zone, "len": 0, "m": False, "c": None, "look": None,
                                 "text": TITLES[kind] + (f" • {zone}" if zone else "")}
        if media or not self._recent_look(stream, LOOK_REPEAT):
            entry["look"] = self._quick_look(stream, {"person": kind == "person", "z": zone, "entry": True},
                                             media if media.startswith("/api/nest/event_media/") else "")
        self._add(entry)

    @callback
    def _on_door(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        sec = self._sec
        if not new or not old or not sec or new.state == old.state or not self._watching():
            return
        states = {"on": True, "off": False, "unlocked": True, "locked": False, "open": True, "closed": False}
        if new.state not in states or old.state not in states:
            return
        d = sec.s["doors"].get(new.entity_id) or {}
        opened = states[new.state]
        word = d.get("on" if opened else "off") or ("opened" if opened else "closed")
        kind = {"unlocked": "unlock", "locked": "lock", "opened": "open", "closed": "close"}.get(word, "open" if opened else "close")
        cams = d.get("cameras") or []
        entry: dict[str, Any] = {"t": time.time(), "d": None, "b": None, "s": cams[0] if cams else "", "k": [kind],
                                 "z": "-", "zone": "", "len": 0, "m": False, "c": None, "look": None,
                                 "text": f"{d.get('name') or new.name} {word}", "entity_id": new.entity_id}
        if opened and cams and not self._recent_look(cams[0], 90):
            entry["look"] = self._quick_look(cams[0], {"entry": True})
        self._add(entry)

    @callback
    def package(self, stream: str, t: float, what: str, look: str, after: float | None = None) -> None:
        """A package that was not at the door before (see watches.py)."""
        if not self._watching():
            return
        e = None if after else next((e for e in self.entries if e["s"] == stream and {"person", "ring"} & set(e["k"])
                                     and abs(e["t"] - t) <= MERGE_AFTER), None)
        if e:
            e["k"], e["package"] = [*(k for k in e["k"] if k != "package"), "package"], what
            self._changed()
            return
        self._add({"t": t, "d": None, "b": None, "s": stream, "k": ["package"], "z": "-", "zone": "", "len": 0, "m": False,
                   "c": what or None, "look": look or None, "text": "Package at the door", "after": after})

    @callback
    def _on_look(self, event: Event) -> None:
        name = str(event.data.get("name") or "")
        p = self._pending.pop(name, None)
        if not p or not event.data.get("ok", True):
            return
        if p.get("person"):
            self.last_person[p["s"]] = {"t": p["t"], "z": p.get("z", ""), "f": f"{name}.webp"}
            self._changed()
        if p.get("entry") and self.ai_task:
            e = next((e for e in self.entries if e.get("look") == name), None)
            if e:
                self.hass.async_create_background_task(
                    self._caption(e, f"media-source://media_source/local/{ROOT}/.looks/{name}.webp", "image/webp"),
                    "best_nest caption")

    async def _load_zone_names(self) -> None:
        from . import _folder, _read
        d = await self.hass.async_add_executor_job(_read, _folder(self.hass))
        self._zone_names = {k: v for k, v in (d.get("zones") or {}).items() if isinstance(v, str)}

    def _counts(self, stream: str, kinds: list[str], zones: str) -> bool:
        """Would this event count (the same rule as a Nest event's): a ring or a door always; otherwise a zone that
        counts for the camera (the settings' `zones`: its zone names, or "*" for any but the broad ones), or any zone
        when the camera has no list. `zones` is the recording's zone slugs, comma-separated, "-" for none."""
        if {"ring", "open", "unlock", "close", "lock"} & set(kinds):
            return True
        sec = self._sec
        want = sec.s.get("zones", {}).get(stream) if sec else None
        if not want:
            return True
        found = [z for z in zones.split(",") if z and z != "-"]
        if not found and sec.s.get("default_zone", {}).get(stream):
            found = [slug(sec.s["default_zone"][stream])]
        if "*" in want:
            broad = re.compile(sec.s["broad_zones"])
            return any(not broad.search(self._zone_names.get(z, z)) and not broad.search(z) for z in found)
        return any(z in {slug(w) for w in want} for z in found)

    def _rec_text(self, kinds: list[str], zones: str) -> str:
        kind = next((k for k in ("ring", "person", "open", "unlock", "motion", "sound", "close", "lock") if k in kinds),
                    kinds[0] if kinds else "")
        z = next((z for z in zones.split(",") if z and z != "-"), "")
        name = self._zone_names.get(z) or (z[2:] if z.startswith("D-") else z).replace("-", " ")   # D-<door name>: a door
        return TITLES.get(kind, kind.capitalize()) + (f" • {name}" if name else "")

    @callback
    def _on_update(self, event: Event) -> None:
        day, file = str(event.data.get("day") or ""), str(event.data.get("file") or "")
        m = FILE_RE.match(file)
        if not m or not DAY_RE.match(day):
            return
        base = file[:-4]
        if any(e.get("b") == base for e in self.entries):
            return
        hh, mm, ss, stream, kinds, zones, late, length, moved = m.groups()
        try:
            local = dt_util.parse_datetime(f"{day}T{hh}:{mm}:{ss}")
            t = dt_util.as_utc(local.replace(tzinfo=dt_util.get_default_time_zone())).timestamp() if local else 0
        except (TypeError, ValueError):
            t = dt_util.utcnow().timestamp()
        rec = {"d": day, "b": base, "len": int(length), "m": moved == "m1"}
        # The recording of an event that already has an entry (a quick look, a door): added to it.
        e = next((e for e in self.entries if e["s"] == stream and not e.get("b") and e["k"] != ["package"] and -MERGE_BEFORE <= e["t"] - t <= MERGE_AFTER), None)
        if e:
            e.update(rec)
            e["k"] = sorted(set(e["k"]) | set(kinds.split(",")))
            self._changed()
            if e.get("c"):
                self.hass.async_create_task(get_search(self.hass).told([e]))
            if self.ai_task and not e.get("c") and not e.get("look") and CAPTION_KINDS & set(e["k"]):
                self._caption_rec(e)
            return
        # Only while watching (away, or night): a camera that also records while someone's home (option record_always,
        # 2026-12-06) keeps those clips on the history page, not on the "while you were away" timeline (no plan
        # bubbles, no AI captions for our own comings and goings).
        if not self._watching():
            return
        if not self._counts(stream, kinds.split(","), zones):
            return   # e.g. a person on the street: on the history page, not on the timeline
        if any(z and z != "-" and z not in self._zone_names for z in zones.split(",")):
            self.hass.async_create_task(self._load_zone_names())   # a zone the add-on just met: its name next time
        entry = {"t": t, "s": stream, "k": kinds.split(","), "z": zones, "zone": "", "c": None, "look": None,
                 "text": self._rec_text(kinds.split(","), zones), **rec}
        self._add(entry)
        if self.ai_task and CAPTION_KINDS & set(entry["k"]):
            self._caption_rec(entry)

    def _caption_rec(self, entry: dict[str, Any]) -> None:
        self.hass.async_create_background_task(
            self._caption(entry, f"media-source://media_source/local/{ROOT}/{entry['d']}/{entry['b']}.jpg", "image/jpeg"),
            "best_nest caption")

    def _cars(self) -> str:
        cars = str(self.options.get(CONF_CARS) or "").strip()
        if cars.startswith(("input_text.", "text.")):
            st = self.hass.states.get(cars)
            cars = st.state.strip() if st and st.state not in ("unknown", "unavailable") else ""
        if not cars:
            return ""
        if not cars.endswith((".", "!")):
            cars += "."
        return (f"The household's own cars: {cars} When a car in a picture clearly matches one, call it by its owner's "
                "name ('Sam's car came home at 6:22 PM'), never just its colour. Never name people. ")

    async def _caption(self, entry: dict[str, Any], media: str, mime: str) -> None:
        camera = self.cameras().get(entry["s"], entry["s"].replace("_", " "))
        text = entry.get("text") or ", ".join(TITLES.get(k, k) for k in entry["k"] if k != "test")
        text = f"{text} · {camera}" if camera and camera not in text else text
        when = dt_util.as_local(dt_util.utc_from_timestamp(entry["t"])).strftime("%I:%M %p").lstrip("0")
        try:
            resp = await self.hass.services.async_call(
                "ai_task", "generate_data",
                {"task_name": "Best Nest Camera caption", "entity_id": self.ai_task,
                 "instructions": PROMPT.format(text=text, when=when, cars=self._cars()),
                 "attachments": [{"media_content_id": media, "media_content_type": mime}]},
                blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001 - a caption is a nice-to-have
            _LOGGER.debug("Best Nest Camera caption failed: %s", err)
            return
        out = (resp or {}).get("data") if isinstance(resp, dict) else None
        if isinstance(out, str) and out.strip():
            # The caption only: when the AI thinks aloud first, its answer is the last line.
            out = [ln for ln in out.strip().splitlines() if ln.strip()][-1]
            entry["c"] = out.strip().strip('"')[:160]
            self._changed()
            await get_search(self.hass).told([entry])   # kept with the recording, also after the entry has gone
            self.hass.bus.async_fire("bestnest_timeline_caption", {"look": entry.get("look"), "b": entry.get("b"),
                                                                   "caption": entry["c"]})
