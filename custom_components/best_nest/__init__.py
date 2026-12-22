"""Best Nest Camera: the history of your Nest cameras' events, recorded by the Best Nest Camera add-on.

The add-on records each event's clip into the media folder (local/bestnest) and writes which camera each stream is
(.cameras.json), Nest's zone names (.zones.json) and its settings (.settings.json). This integration shows them:
a sidebar page and a card (best-nest-history-card, loaded on every dashboard), and a sensor that changes whenever a
clip is added, so the card refreshes.
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import voluptuous as vol

from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.frontend import add_extra_js_url, async_remove_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.loader import async_get_integration

from .const import (CARD, CONF_AI_TASK, CONF_REC_ALWAYS, CONF_REC_NEVER, CONF_RULES, CONF_SECURITY, CONF_TABS, CONF_TITLE,
                    DEFAULT_TITLE, DOMAIN, PANEL_URL, ROOT, URL_BASE)
from .alerts import async_setup_alerts, async_setup_picture, async_setup_tools
from .rules import RESPOND_URL, Security, async_setup_rule_services, validate
from .search import ws_captions, ws_search
from .timeline import Timeline
from .watches import Watches

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR, Platform.CAMERA, Platform.SWITCH, Platform.BUTTON, Platform.BINARY_SENSOR]
STREET = re.compile(r"sidewalk|street|road", re.I)  # zones listed last in the filter
SCOPE = {"away": "recorded while away", "always": "", "never": "not recording"}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = hass.data.setdefault(DOMAIN, {})
    url = f"{URL_BASE}/{CARD}?v={(await async_get_integration(hass, DOMAIN)).version}"
    if not data.get("frontend"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(URL_BASE, str(Path(__file__).parent / "frontend"), False)])
        add_extra_js_url(hass, url)
        add_extra_js_url(hass, f"{URL_BASE}/best-nest-camera-card.js?v={(await async_get_integration(hass, DOMAIN)).version}")
        add_extra_js_url(hass, f"{URL_BASE}/best-nest-map-card.js?v={(await async_get_integration(hass, DOMAIN)).version}")
        websocket_api.async_register_command(hass, ws_config)
        websocket_api.async_register_command(hass, ws_seen)
        websocket_api.async_register_command(hass, ws_search)
        websocket_api.async_register_command(hass, ws_captions)
        data["frontend"] = True
    files = await hass.async_add_executor_job(_read, _folder(hass))
    data["cameras"], data["devices"] = files["cameras"], files["devices"]
    # Which cameras record while someone's home, or never: for the add-on (it re-reads the file before each recording).
    await hass.async_add_executor_job(_write_record, _folder(hass), entry.options.get(CONF_REC_ALWAYS) or [],
                                      entry.options.get(CONF_REC_NEVER) or [])
    entry.async_on_unload(entry.add_update_listener(_reload))
    if not hass.services.has_service(DOMAIN, "send_alert"):
        async_setup_alerts(hass, entry)
        async_setup_tools(hass)
        async_setup_picture(hass)
        async_setup_rule_services(hass)

        async def mark_seen(call) -> None:
            tl = hass.data[DOMAIN].get("timeline")
            if tl:
                tl.mark_seen()
        hass.services.async_register(DOMAIN, "mark_seen", mark_seen)
    # The alert rules (options "rules" + "security"; none = no alerts of Best Nest Camera's own)
    try:
        rules, settings = validate(entry.options.get(CONF_RULES), entry.options.get(CONF_SECURITY))
    except vol.Invalid as err:
        _LOGGER.error("Best Nest Camera alert rules are not valid, none are used: %s", err)
        rules, settings = validate([], {})
    security = Security(hass, rules, settings, lambda: hass.data[DOMAIN].get("devices", {}))
    await security.async_load()
    data["security"] = security
    entry.async_on_unload(security.unload)
    timeline = Timeline(hass, entry.options.get(CONF_AI_TASK), lambda: _names(hass.data[DOMAIN].get("cameras", {})),
                        dict(entry.options))
    await timeline.async_load()
    data["timeline"] = timeline
    entry.async_on_unload(timeline.unload)
    watches = Watches(hass, entry, settings)
    await watches.async_load()
    data["watches"] = watches
    entry.async_on_unload(watches.unload)
    # The page's name (option "title"): in the sidebar and in the page's header
    title = str(entry.options.get(CONF_TITLE) or "").strip() or DEFAULT_TITLE
    await panel_custom.async_register_panel(
        hass, webcomponent_name="best-nest-panel", frontend_url_path=PANEL_URL, module_url=url,
        sidebar_title=title, sidebar_icon="mdi:cctv", require_admin=False, config={"title": title})
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _folder(hass: HomeAssistant) -> str:
    return os.path.join(hass.config.media_dirs.get("local") or "/media", ROOT)


def _names(cameras: dict[str, str]) -> dict[str, str]:
    """Stream -> camera name: "Front Yard camera" -> "Front Yard" (the chips and rows say camera names)."""
    return {k: re.sub(r"\s+cam(era)?$", "", v, flags=re.I) or v for k, v in cameras.items()}


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    async_remove_panel(hass, PANEL_URL)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _write_record(folder: str, always: list[str], never: list[str]) -> None:
    """The per-camera recording rules for the add-on (.record.json); never wins over always."""
    cams = {s: "always" for s in always}
    cams.update({s: "never" for s in never})
    try:
        os.makedirs(folder, exist_ok=True)
        tmp = os.path.join(folder, ".record.json.tmp")
        with open(tmp, "w") as f:
            json.dump({"cameras": cams}, f)
        os.replace(tmp, os.path.join(folder, ".record.json"))
    except OSError as err:
        _LOGGER.warning("Best Nest Camera: couldn't save the per-camera recording settings: %s", err)


def _read(folder: str) -> dict:
    def load(name: str) -> dict:
        try:
            with open(os.path.join(folder, name)) as f:
                v = json.load(f)
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}
    return {"cameras": load(".cameras.json"), "zones": load(".zones.json"), "settings": load(".settings.json"),
            "devices": load(".devices.json")}


@websocket_api.websocket_command({vol.Required("type"): "best_nest/config"})
@websocket_api.async_response
async def ws_config(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """What the card needs: camera and zone names, how long clips are kept, when they're recorded."""
    d = await hass.async_add_executor_job(_read, _folder(hass))
    settings = d["settings"]
    hass.data.setdefault(DOMAIN, {})["cameras"] = d["cameras"]
    hass.data[DOMAIN]["devices"] = d["devices"]
    cameras = dict(sorted(_names(d["cameras"]).items(), key=lambda kv: kv[1].lower()))
    zones = dict(sorted(d["zones"].items(), key=lambda kv: (bool(STREET.search(kv[1])), kv[1].lower())))
    reg = er.async_get(hass)
    sensor = reg.async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_last_event")
    # Each stream's camera entity (the live view when the WebRTC Camera card isn't installed), its Nest event entities
    # (the "Last: Person · 6:32 PM" line under it on the Cameras tabs) and whether it's a doorbell.
    entities, events, doorbells = {}, {}, []
    devreg = dr.async_get(hass)
    for stream, device in d["devices"].items():
        ents = er.async_entries_for_device(reg, device)
        cam = next((e.entity_id for e in ents if e.domain == "camera"), None)
        if cam:
            entities[stream] = cam
        evs = sorted(e.entity_id for e in ents if e.domain == "event" and not e.disabled_by)
        if evs:
            events[stream] = evs
        dev = devreg.async_get(device)
        if dev and "doorbell" in f"{dev.model or ''} {dev.name or ''}".lower():
            doorbells.append(stream)
    entry = next(iter(hass.config_entries.async_entries(DOMAIN)), None)
    tabs = _tabs((entry.options.get(CONF_TABS) if entry else None), cameras, doorbells)
    # Under the list: when clips are recorded. Some cameras recording at home too: no single answer, so none.
    scope = SCOPE.get(settings.get("record", "away"), "")
    if entry and (entry.options.get(CONF_REC_ALWAYS) or entry.options.get(CONF_REC_NEVER)):
        scope = ""
    connection.send_result(msg["id"], {
        "root": ROOT, "sensor": sensor or "sensor.bestnest_last_event", "keep_days": settings.get("keep_days", 14),
        "cameras": cameras, "zones": zones, "scope": scope,
        "url_path": PANEL_URL, "entities": entities, "events": events, "tabs": tabs,
        "ai": bool(entry and entry.options.get(CONF_AI_TASK)),   # the AI search button
        # A doorbell's page has "Respond": the Google Home app (Quick Responses, talk), or the setting respond_url
        "respond": {"url": str(((entry.options.get("security") or {}) if entry else {}).get("respond_url", RESPOND_URL)),
                    "cameras": doorbells},
    })


def _tabs(option, cameras: dict[str, str], doorbells: list[str]) -> list[dict]:
    """The page's camera tabs. From the camera_tabs option ([{name, cameras: [stream, ...]}], unknown streams dropped,
    a camera in no tab joins the first), else one "Cameras" tab and one "Doorbell" tab for the doorbells."""
    tabs = []
    if isinstance(option, list):
        for t in option:
            if isinstance(t, dict) and t.get("name"):
                cams = [c for c in (t.get("cameras") or []) if c in cameras]
                if cams:
                    tabs.append({"name": str(t["name"]), "cameras": cams})
    if not tabs:
        rest = [c for c in cameras if c not in doorbells]
        tabs = ([{"name": "Cameras", "cameras": rest}] if rest else []) + \
               ([{"name": "Doorbell" if len(doorbells) == 1 else "Doorbells", "cameras": doorbells}] if doorbells else [])
    seen = {c for t in tabs for c in t["cameras"]}
    if tabs and (left := [c for c in cameras if c not in seen]):
        tabs[0]["cameras"] += left
    return tabs


@websocket_api.websocket_command({vol.Required("type"): "best_nest/timeline_seen"})
@callback
def ws_seen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """The timeline card's "Mark as seen"."""
    tl = hass.data.get(DOMAIN, {}).get("timeline")
    if tl:
        tl.mark_seen()
    connection.send_result(msg["id"], {})
