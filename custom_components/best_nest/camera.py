"""Best Nest Camera alert views: camera.bestnest_alert_view_01..NN, one per recent alert (they go round).

What a notification shows: its picture is the view's still (the alert's frame; the moment with the most movement once
the recording is done), and pressing it plays the view: the camera live for the first seconds after the alert, then
the alert's recording with a yellow box following what moved (the add-on's alertview / alertstill).
"""
from __future__ import annotations

import os

import aiohttp

from homeassistant.components.camera import Camera
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_aiohttp_proxy_web, async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import ADDON_CGI, CONF_SLOTS, DOMAIN, EVENT_SNAPSHOT, SLOTS


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    from . import _folder, _names
    folder = _folder(hass)
    names = _names(hass.data[DOMAIN].get("cameras", {}))
    slots = int(entry.options.get(CONF_SLOTS, SLOTS))
    add([AlertView(n) for n in range(1, slots + 1)] + [Snapshot(s, names[s], folder) for s in sorted(names)]
        + [LastPerson(s, names[s], folder) for s in sorted(names)]
        + [WatchLook(w, folder) for w in ("package", "garage") if (hass.data[DOMAIN]["watches"].pkg if w == "package"
                                                                    else hass.data[DOMAIN]["watches"].gar).get("camera")])


class Snapshot(Camera):
    """camera.bestnest_<stream>_snapshot: the camera's latest frame (the add-on saves one about once a minute while
    someone watches the camera, and Nest's own picture of an event), for dashboard posters while a stream starts.
    Attribute snapshot_time: when it was taken."""

    _attr_should_poll = False
    _attr_icon = "mdi:image"

    def __init__(self, stream: str, name: str, folder: str) -> None:
        super().__init__()
        self.bn_stream = stream   # not self.stream: that's Home Assistant's own camera stream
        self.path = os.path.join(folder, ".snapshots", f"{stream}.jpg")
        self._attr_name = f"Best Nest Camera {name} snapshot"
        self._attr_unique_id = f"{DOMAIN}_{stream}_snapshot"
        self.entity_id = f"camera.bestnest_{stream}_snapshot"   # predictable for dashboards, whatever the camera's name
        self._t: float | None = None
        self._event_t: float | None = None   # when Nest's own picture of an event last became the snapshot

    @property
    def extra_state_attributes(self) -> dict:
        return {"stream": self.bn_stream, "snapshot_time": self._t, "event_time": self._event_t}

    async def async_added_to_hass(self) -> None:
        self._t = await self.hass.async_add_executor_job(lambda: os.path.getmtime(self.path) if os.path.exists(self.path) else None)

        @callback
        def on_snap(ev: Event) -> None:
            if ev.data.get("stream") == self.bn_stream:
                self._t = ev.data.get("t")
                if ev.data.get("source") == "event":
                    self._event_t = self._t
                self.async_write_ha_state()
        self.async_on_remove(self.hass.bus.async_listen(EVENT_SNAPSHOT, on_snap))

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        def read() -> bytes | None:
            try:
                with open(self.path, "rb") as f:
                    return f.read()
            except OSError:
                return None
        return await self.hass.async_add_executor_job(read)


class AlertView(Camera):
    _attr_should_poll = False
    _attr_icon = "mdi:cctv"

    def __init__(self, n: int) -> None:
        super().__init__()
        self.slot = f"{n:02d}"
        self._attr_name = f"Best Nest Camera alert view {self.slot}"
        self._attr_unique_id = f"{DOMAIN}_alert_view_{self.slot}"
        self.entity_id = f"camera.bestnest_alert_view_{self.slot}"
        self._attr_entity_registry_visible_default = False  # used by notifications, not dashboards

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        # "motion": the recording's moment with the most movement (after a first frame that showed nobody)
        which = self.hass.data.get(DOMAIN, {}).get("which", {}).get(self.slot)
        try:
            async with async_get_clientsession(self.hass).get(
                    f"{ADDON_CGI}/alertstill?slot={self.slot}{'&which=' + which if which else ''}",
                    timeout=aiohttp.ClientTimeout(total=15)) as r:
                return await r.read() if r.status == 200 else None
        except (aiohttp.ClientError, TimeoutError):
            return None

    async def handle_async_mjpeg_stream(self, request):
        session = async_get_clientsession(self.hass)
        stream = session.get(f"{ADDON_CGI}/alertview?slot={self.slot}", timeout=aiohttp.ClientTimeout(total=None, connect=10))
        return await async_aiohttp_proxy_web(self.hass, request, stream)


class LastPerson(Camera):
    """camera.bestnest_<stream>_last_person: the last person this camera saw while you were away or asleep (its quick
    look, a moving WebP), until someone gets home, "Mark as seen", or a night starts with people home. Attributes:
    time (epoch), zone, file. No picture: unavailable picture (a black frame is never shown as a person)."""

    _attr_should_poll = False
    _attr_icon = "mdi:account-eye"
    content_type = "image/webp"

    def __init__(self, stream: str, name: str, folder: str) -> None:
        super().__init__()
        self.bn_stream = stream
        self.folder = os.path.join(folder, ".looks")
        self._attr_name = f"Best Nest Camera {name} last person"
        self._attr_unique_id = f"{DOMAIN}_{stream}_last_person"
        self.entity_id = f"camera.bestnest_{stream}_last_person"

    @property
    def _lp(self) -> dict:
        tl = self.hass.data[DOMAIN].get("timeline")
        return (tl.last_person.get(self.bn_stream) if tl else None) or {}

    @property
    def extra_state_attributes(self) -> dict:
        lp = self._lp
        return {"stream": self.bn_stream, "time": lp.get("t"), "zone": lp.get("z"), "file": lp.get("f")}

    async def async_added_to_hass(self) -> None:
        tl = self.hass.data[DOMAIN].get("timeline")
        if tl:
            self.async_on_remove(tl.add_listener(self.async_write_ha_state))

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        f = self._lp.get("f")
        if not f or "/" in f:
            return None
        path = os.path.join(self.folder, f)

        def read() -> bytes | None:
            try:
                with open(path, "rb") as fh:
                    return fh.read()
            except OSError:
                return None
        return await self.hass.async_add_executor_job(read)


class WatchLook(Camera):
    """camera.bestnest_package_look / camera.bestnest_garage_look: the AI watch's latest look (the notification's picture)."""

    _attr_should_poll = False
    _attr_icon = "mdi:eye"
    content_type = "image/webp"

    def __init__(self, watch: str, folder: str) -> None:
        super().__init__()
        self.watch = watch
        self.folder = os.path.join(folder, ".looks")
        self._attr_name = f"Best Nest Camera {watch} look"
        self._attr_unique_id = f"{DOMAIN}_{watch}_look"
        self.entity_id = f"camera.bestnest_{watch}_look"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.data[DOMAIN]["watches"].add_listener(self.async_write_ha_state))

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        f = self.hass.data[DOMAIN]["watches"].look_file.get(self.watch)
        if not f or "/" in f:
            return None
        path = os.path.join(self.folder, f)

        def read() -> bytes | None:
            try:
                with open(path, "rb") as fh:
                    return fh.read()
            except OSError:
                return None
        return await self.hass.async_add_executor_job(read)
