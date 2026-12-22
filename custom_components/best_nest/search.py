"""AI search over the recorded events (owner 2026-12-08, as the Nest app's "search your history"): "find what I ask
for", for the camera picked or every camera, whatever filters are on.

Each event's still gets a short caption once, from the AI task chosen in the options (PER_CALL pictures to a call, a
few calls at a time), kept in .storage (best_nest.captions) for as long as the event is. A search then is one text
call: the question and every event's time, camera, what Nest flagged, its zones and its caption; the AI answers with
the numbers of the events that match, best first, and a few words on each.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_AI_TASK, DOMAIN, ROOT

_LOGGER = logging.getLogger(__name__)
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FILE_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})\.([a-z0-9_]+)\.([a-z,]+)\.([A-Za-z0-9,-]+)\.(\d+)\.(\d+)\.(m[01])\.jpg$")
PER_CALL = 10       # pictures in one caption call
AT_ONCE = 4         # caption calls running together
MOST = 400          # events looked at in one search (the newest)
KEEP_DAYS = 60      # descriptions older than this go (recordings are kept for less)
CAPTION_PROMPT = (
    "These are stills from home security camera events, one per event. For each picture, write one short factual "
    "line (at most 20 words) on what can be seen: people (what they wear, carry or do), vehicles (colour, type), "
    "animals, packages, deliveries, and the light (day, night). Never guess or hint who a person is. If nothing "
    "particular is in the picture, say what the scene shows. Answer p1 for picture 1, p2 for picture 2, and so on."
)
SEARCH_PROMPT = (
    "Someone is searching the events of their home security cameras for: \"{q}\"\n"
    "Below is one line per event: its number, when, which camera, what the camera flagged, its zones, and a short "
    "description of its picture. Pick the events that match the search (meaning, not exact words: 'a delivery' "
    "matches a courier leaving a parcel, 'cat' matches an animal that is a cat). Leave out events that don't. "
    "Answer 'matches' with the numbers of the matching events, best match first, separated by commas (empty if none), "
    "and 'why' with a few words for each, in the same order, separated by ' | '.\n\n{lines}"
)


def _events(folder: str, camera: str | None) -> list[dict[str, Any]]:
    """Every kept event with a still, newest first: {key: 'day/base', day, base, t, s, kinds, zones}."""
    out = []
    try:
        days = sorted((d for d in os.listdir(folder) if DAY_RE.match(d)), reverse=True)
    except OSError:
        return out
    for day in days:
        try:
            names = os.listdir(os.path.join(folder, day))
        except OSError:
            continue
        for f in names:
            m = FILE_RE.match(f)
            if not m or (camera and m[4] != camera):
                continue
            base = f[:-4]
            zs = [] if m[6] == "-" else [z for z in m[6].split(",") if z]
            out.append({"key": f"{day}/{base}", "day": day, "base": base, "t": f"{day} {m[1]}:{m[2]}", "s": m[4],
                        "kinds": [k for k in m[5].split(",") if k],
                        "zones": [z[2:].replace("-", " ") + " (door)" if z.startswith("D-") else z.replace("-", " ") for z in zs]})
    out.sort(key=lambda e: e["key"].split("/")[0] + e["base"][:6], reverse=True)
    return out


class Search:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store = Store(hass, 1, f"{DOMAIN}.captions")
        self.captions: dict[str, str] | None = None
        self.lock = asyncio.Lock()

    async def _load(self) -> dict[str, str]:
        if self.captions is None:
            stored = (await self.store.async_load()) or {}
            if self.captions is None:   # nobody else loaded it meanwhile
                self.captions = stored
        return self.captions

    async def told(self, entries: list[dict[str, Any]]) -> dict[str, str]:
        """Every description there is, by 'day/recording': those of searches, and the timeline's (0.13.18), which only
        lived as long as their timeline entry. New ones are kept."""
        captions = await self._load()
        new = {f"{e['d']}/{e['b']}": e["c"] for e in entries if e.get("c") and e.get("d") and e.get("b")}
        new = {k: v for k, v in new.items() if v not in captions.get(k, "")}
        if new:
            for k, v in new.items():
                captions[k] = f"{v} · {captions[k]}"[:400] if captions.get(k) else v
            oldest = (dt_util.now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
            for k in [k for k in captions if k[:10] < oldest]:
                del captions[k]
            self.store.async_delay_save(lambda: self.captions, 10)
        return captions

    async def _ask(self, ai: str, task: str, prompt: str, structure: dict, attach: list | None = None) -> dict | None:
        data = {"task_name": task, "entity_id": ai, "instructions": prompt, "structure": structure}
        if attach:
            data["attachments"] = attach
        try:
            resp = await self.hass.services.async_call("ai_task", "generate_data", data, blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001 - one batch failing leaves those events without a caption
            _LOGGER.warning("Best Nest Camera search: %s failed: %s", task, err)
            return None
        d = (resp or {}).get("data") if isinstance(resp, dict) else None
        return d if isinstance(d, dict) else None

    async def _caption(self, ai: str, batch: list[dict]) -> None:
        structure = {f"p{k + 1}": {"description": f"What picture {k + 1} shows", "required": True, "selector": {"text": {}}}
                     for k in range(len(batch))}
        attach = [{"media_content_id": f"media-source://media_source/local/{ROOT}/{e['key']}.jpg",
                   "media_content_type": "image/jpeg"} for e in batch]
        d = await self._ask(ai, "Best Nest Camera event captions", CAPTION_PROMPT, structure, attach)
        for k, e in enumerate(batch):
            text = str((d or {}).get(f"p{k + 1}") or "").strip()
            if text:
                self.captions[e["key"]] = text[:300]

    async def run(self, folder: str, query: str, camera: str | None, names: dict[str, str]) -> dict[str, Any]:
        entry = next(iter(self.hass.config_entries.async_entries(DOMAIN)), None)
        ai = entry.options.get(CONF_AI_TASK) if entry else None
        if not ai:
            return {"error": "no_ai"}
        async with self.lock:   # two searches at once would caption the same pictures twice
            await self._load()
            events = await self.hass.async_add_executor_job(_events, folder, camera)
            total = len(events)
            events = events[:MOST]
            todo = [e for e in events if e["key"] not in self.captions]
            sem = asyncio.Semaphore(AT_ONCE)

            async def one(batch):
                async with sem:
                    await self._caption(ai, batch)
            await asyncio.gather(*(one(todo[i:i + PER_CALL]) for i in range(0, len(todo), PER_CALL)))
            # Captions of events no longer kept go
            keep = {e["key"] for e in await self.hass.async_add_executor_job(_events, folder, None)}
            self.captions = {k: v for k, v in self.captions.items() if k in keep}
            await self.store.async_save(self.captions)
        if not events:
            return {"matches": [], "searched": 0, "total": total}
        lines = "\n".join(
            f"{n + 1}. {e['t']} | {names.get(e['s'], e['s'])} | {', '.join(e['kinds'])} | {', '.join(e['zones']) or '-'} | "
            f"{self.captions.get(e['key'], '(no description)')}" for n, e in enumerate(events))
        structure = {
            "matches": {"description": "Numbers of the matching events, best first, comma separated", "required": True,
                        "selector": {"text": {}}},
            "why": {"description": "A few words for each match, same order, separated by ' | '", "required": False,
                    "selector": {"text": {}}},
        }
        d = await self._ask(ai, "Best Nest Camera event search", SEARCH_PROMPT.format(q=query, lines=lines), structure)
        if d is None:
            return {"error": "ai_failed"}
        nums = [int(x) for x in re.findall(r"\d+", str(d.get("matches") or ""))]
        why = [w.strip() for w in str(d.get("why") or "").split("|")]
        out, seen = [], set()
        for k, n in enumerate(nums):
            if 1 <= n <= len(events) and n not in seen:
                seen.add(n)
                e = events[n - 1]
                out.append({"day": e["day"], "base": e["base"], "why": why[k] if k < len(why) else ""})
        return {"matches": out, "searched": len(events), "total": total, "captioned": len(todo)}


def get_search(hass: HomeAssistant) -> Search:
    data = hass.data.setdefault(DOMAIN, {})
    return data.get("search") or data.setdefault("search", Search(hass))


@websocket_api.websocket_command({vol.Required("type"): "best_nest/captions"})
@websocket_api.async_response
async def ws_captions(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """The descriptions the AI has written so far, for cards that search or show recordings. Asks the AI nothing."""
    timeline = hass.data.get(DOMAIN, {}).get("timeline")
    connection.send_result(msg["id"], {"captions": await get_search(hass).told(timeline.entries if timeline else [])})


@websocket_api.websocket_command({
    vol.Required("type"): "best_nest/search",
    vol.Required("query"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Optional("camera"): vol.Any(None, vol.Match(r"^[a-z0-9_]+$")),
})
@websocket_api.async_response
async def ws_search(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    from . import _folder, _names   # (circular at import time)
    data = hass.data.setdefault(DOMAIN, {})
    search = get_search(hass)
    names = _names(data.get("cameras", {}))
    connection.send_result(msg["id"], await search.run(_folder(hass), msg["query"].strip(), msg.get("camera"), names))
