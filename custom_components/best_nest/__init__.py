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
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from .const import CARD, CONF_AI_TASK, CONF_RULES, CONF_SECURITY, DOMAIN, PANEL_URL, ROOT, URL_BASE
from .alerts import async_setup_alerts, async_setup_picture, async_setup_tools
from .rules import Security, async_setup_rule_services, validate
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
        data["frontend"] = True
    files = await hass.async_add_executor_job(_read, _folder(hass))
    data["cameras"], data["devices"] = files["cameras"], files["devices"]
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
    await panel_custom.async_register_panel(
        hass, webcomponent_name="best-nest-panel", frontend_url_path=PANEL_URL, module_url=url,
        sidebar_title="Best Nest Camera", sidebar_icon="mdi:cctv", require_admin=False, config={})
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
    # Each stream's camera entity (the live view when the WebRTC Camera card isn't installed)
    entities = {}
    for stream, device in d["devices"].items():
        cam = next((e.entity_id for e in er.async_entries_for_device(reg, device) if e.domain == "camera"), None)
        if cam:
            entities[stream] = cam
    connection.send_result(msg["id"], {
        "root": ROOT, "sensor": sensor or "sensor.bestnest_last_event", "keep_days": settings.get("keep_days", 14),
        "cameras": cameras, "zones": zones, "scope": SCOPE.get(settings.get("record", "away"), ""),
        "url_path": PANEL_URL, "entities": entities,
    })


@websocket_api.websocket_command({vol.Required("type"): "best_nest/timeline_seen"})
@callback
def ws_seen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """The timeline card's "Mark as seen"."""
    tl = hass.data.get(DOMAIN, {}).get("timeline")
    if tl:
        tl.mark_seen()
    connection.send_result(msg["id"], {})
