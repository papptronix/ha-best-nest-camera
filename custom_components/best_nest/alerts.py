"""best_nest.send_alert: a camera alert notification that plays the camera live, then the alert's recording.

1. The next alert view (camera.bestnest_alert_view_NN, they go round) is pointed at this alert: the add-on saves a
   frame, starts recording the camera, and the view plays it live for the first seconds, then the recording with a
   yellow box following what moved.
2. The notification goes out at once (critical if asked) with that view: its picture is the alert's frame, and pressing
   it (on iOS) plays the view.
3. With an AI task chosen in Best Nest Camera's options and `describe` on: once the add-on has a sharp frame, the AI says what
   it shows and the notification is updated quietly ("A delivery driver is leaving a parcel at the door."). A doorbell's
   own picture of the event, when Nest sends one, is shown to the AI too, and becomes the alert's picture if it shows
   the visitor better. When the AI can't see the alert's subject, it looks again at the recording's moment with the
   largest yellow box; if it finds the subject there, that sentence and that frame update the notification. With
   `verify` on and nobody on either look (or nothing moved), it's relabelled "Probably a false alarm" (rain on the
   lens, a cobweb, a shadow). Option "Your cars": the AI names the household's cars ("Sam's car pulled in"); people
   are never named.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import urllib.parse
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import ADDON_CGI, CONF_AI_TASK, CONF_CARS, CONF_SLOTS, DOMAIN, EVENT_ALERT, ROOT, SLOTS

_LOGGER = logging.getLogger(__name__)
SCHEMA = vol.Schema({
    vol.Required("camera"): cv.string,               # a go2rtc stream name or the Nest camera entity
    vol.Required("title"): cv.string,
    vol.Optional("message", default=""): cv.string,
    vol.Required("notify"): vol.All(cv.ensure_list, [cv.string]),  # notify.mobile_app_... services
    vol.Optional("critical", default=False): cv.boolean,
    vol.Optional("level"): vol.In(["critical", "time-sensitive", "active", "passive"]),  # instead of critical
    vol.Optional("describe", default=True): cv.boolean,  # (and the switch "AI alert descriptions" is on)
    vol.Optional("verify", default=True): cv.boolean,    # nobody on either AI look -> "Probably a false alarm" (and its switch)
    vol.Optional("seconds", default=20): vol.All(vol.Coerce(int), vol.Range(min=5, max=60)),
    vol.Optional("url"): cv.string,                   # where tapping the notification goes
    vol.Optional("nest_media"): cv.string,            # a nest_event's attachment.video: Nest's own clip of the moment
    vol.Optional("data", default={}): dict,           # more notification data, e.g. actions (buttons), group
})
# The AI's looks. Picture 1 = the alert view (the alert's frame a few seconds in). With a fresh picture of the event from
# Nest itself (a doorbell's), that is picture 2 and the AI picks the one that shows the subject better.
DESCRIBE = (
    "A home security camera ({camera}) is attached to this alert, just sent to the owners' phones: '{title}' "
    "('{message}'). Picture 1 is that camera a few seconds after the alert.{p2}{choose}"
    "Write ONE short sentence (at most 16 words) to add to the notification: what the camera shows that matters for this "
    "alert. For a person, motion or doorbell alert: the people (how many, what they are doing or carrying, e.g. 'A "
    "delivery driver is leaving a parcel at the door'), vehicles, animals. For a door or garage alert: whether anyone "
    "is there and, if it can be seen, whether the door is open. Plain words, no preamble, no quotes. Never guess or "
    "hint who a person is (not even 'probably one of the owners') and don't describe the house. If no person is visible, "
    "say so in a few words ('Nobody in view.') and add anything notable (water drops, fog, dirt, a cobweb or glare on "
    "the lens that blurs the view: 'Nobody in view; water drops on the lens.'; a parcel left at the door, a car in the "
    "driveway). If the pictures are black, grey or unreadable, leave the description empty. "
)
P2 = " Picture 2 is the camera's last saved picture, usually of the event as it happened."
CHOOSE = (" The notification can show either picture: set 'show' to 2 if picture 2 shows what the alert is about (the "
          "person, car or animal) more clearly than picture 1 (e.g. picture 1 has only a blur or an empty doorway), else "
          "1. Describe the picture you chose, as it happened. ")
SECOND = (
    "A home security camera ({camera}) sent this alert to the owners' phones: '{title}' ('{message}'). Picture 1 is the "
    "camera a few seconds after the alert{described}. Picture 2 is a moment from the alert's {secs}-second recording, "
    "with a yellow box drawn around what moved. Write ONE short sentence (at most 16 words) to add to the notification: "
    "what the camera caught that matters for this alert, mainly what is in the yellow box (people: how many, what they "
    "are doing or carrying; vehicles; animals). Plain words, no preamble, no quotes, don't mention the box or the "
    "pictures. Never guess or hint who a person is (not even 'probably one of the owners') and don't describe the house. "
    "If picture 2 shows nobody either (the box is only on leaves, a shadow, a light or something on the lens), say "
    "'Nobody in view.' (or 'Nobody in view; water drops on the lens.' if drops, fog or a cobweb on the lens are what "
    "moved). If the pictures are black, grey or unreadable, leave the description empty. "
)
# The household's own cars (option "Your cars"): the AI names a matching car after its owner. Who's home tells a
# look-alike from the real one. Only cars: people are never named.
CARS = (
    "Cars only: the household's own cars are: {cars} When a car clearly matches one of these, call it by its owner's "
    "name (e.g. 'Sam's car pulled into the garage'). To judge a look-alike car, the owners' phones say: {people}. If "
    "the owner has been away a while and the car is just parked there, say 'a black SUV like Sam's' instead. This "
    "list is ONLY for naming cars: never use it to say or hint who a person is or might be (no 'likely a household "
    "member', no names for people). "
)
DESC = {"description": "The sentence for the notification (empty if the pictures are unreadable)", "required": True,
        "selector": {"text": {}}}
STRUCTURE = {
    "description": DESC,
    "show": {"description": "Which picture the notification should show: 1 or 2", "required": False,
             "selector": {"number": {"min": 1, "max": 2}}},
    "subject_visible": {"description": "Whether the person, vehicle or animal this alert is about can be seen",
                        "required": False, "selector": {"boolean": {}}},
}
STRUCTURE2 = {
    "description": DESC,
    "subject_visible": {"description": "Whether picture 2 shows the person, vehicle or animal this alert is about",
                        "required": True, "selector": {"boolean": {}}},
}
QUIET = {"sound": "none", "interruption-level": "passive"}   # updates swap the text without a second banner or sound
EVENT_FRESH = 60   # seconds: Nest's picture of the event counts as this alert's


def async_setup_alerts(hass: HomeAssistant, entry) -> None:
    from homeassistant.helpers.storage import Store
    slots: Store[dict[str, Any]] = Store(hass, 1, "best_nest.alerts")   # the last view used, kept over restarts

    async def load() -> None:
        hass.data[DOMAIN]["slot"] = int(((await slots.async_load()) or {}).get("slot", 0))
        hass.data[DOMAIN]["slot_store"] = slots
    hass.async_create_task(load())

    async def send(call: ServiceCall) -> None:
        hass.async_create_background_task(_send(hass, entry, dict(call.data)), "best_nest alert")

    hass.services.async_register(DOMAIN, "send_alert", send, schema=SCHEMA)


async def _stream_of(hass: HomeAssistant, camera: str) -> str | None:
    if not camera.startswith("camera."):
        return camera
    from . import _folder, _read  # the add-on's stream -> device file
    d = await hass.async_add_executor_job(_read, _folder(hass))
    ent = er.async_get(hass).async_get(camera)
    return next((s for s, dev in d["devices"].items() if ent and ent.device_id == dev), None)


async def _send(hass: HomeAssistant, entry, data: dict[str, Any]) -> None:
    stream = await _stream_of(hass, data["camera"])
    level = data.get("level") or ("critical" if data["critical"] else "active")
    push = data["data"].get("push") or _push(level)
    if not stream:
        # Not one of Best Nest Camera's cameras: a plain notification with the camera's picture.
        _LOGGER.debug("Best Nest Camera alert: no camera stream for %s", data["camera"])
        extra = {**({"entity_id": data["camera"]} if data["camera"].startswith("camera.") else {}),
                 **({"url": data["url"]} if data.get("url") else {}),
                 **{k: v for k, v in data["data"].items() if k != "push"}, "push": push}
        await _notify(hass, data["notify"], data["title"], data["message"] or "Camera alert", extra)
        return
    store = hass.data[DOMAIN]
    slot = f"{store.get('slot', 0) % int(entry.options.get(CONF_SLOTS, SLOTS)) + 1:02d}"
    store["slot"] = int(slot)
    if "slot_store" in store:
        store["slot_store"].async_delay_save(lambda: {"slot": store["slot"]}, 1)
    store.setdefault("which", {})[slot] = None   # the view's picture: the alert's frame
    name = f"bn{int(time.time())}{slot}"
    view = f"camera.bestnest_alert_view_{slot}"
    reg = er.async_get(hass)
    view = reg.async_get_entity_id("camera", DOMAIN, f"{DOMAIN}_alert_view_{slot}") or view
    # Wait for the add-on's "still ready" / "recording done" for this slot from here on.
    ready: dict[str, asyncio.Future] = {"still": hass.loop.create_future(), "motion": hass.loop.create_future()}

    @callback
    def on_alert(ev: Event) -> None:
        if str(ev.data.get("slot")) == slot and ev.data.get("stage") in ready and not ready[ev.data["stage"]].done():
            ready[ev.data["stage"]].set_result(ev.data)

    unsub = hass.bus.async_listen(EVENT_ALERT, on_alert)
    base: dict[str, Any] = {}
    try:
        q = {"slot": slot, "src": stream, "name": name, "secs": data["seconds"]}
        if data.get("nest_media", "").startswith("/api/nest/event_media/"):
            q["nest"] = data["nest_media"]
        try:
            async with async_get_clientsession(hass).get(f"{ADDON_CGI}/alert?{urllib.parse.urlencode(q)}",
                                                         timeout=aiohttp.ClientTimeout(total=10)) as r:
                await r.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.warning("Best Nest Camera alert: the add-on didn't answer (%s); sending without the live view", err)
        tag = f"bestnest_{name}"
        base = {"entity_id": view, "tag": tag, "group": "bestnest", **({"url": data["url"]} if data.get("url") else {}),
                **{k: v for k, v in data["data"].items() if k != "push"}}
        # A later alert can take over this notification (the same tag, e.g. a ring replacing "Person seen"): from then on
        # this alert's AI updates would overwrite it, so they stop (_describe checks the owner).
        store.setdefault("tag_owner", {})[base["tag"]] = name
        data["_alert"] = name
        await _notify(hass, data["notify"], data["title"], data["message"] or "Camera alert", {**base, "push": push})
        ai = entry.options.get(CONF_AI_TASK)
        sw = getattr(store.get("security"), "switch", {})
        data["verify"] = data["verify"] and sw.get("verify", True)
        if data["describe"] and sw.get("describe", True) and ai:
            try:
                await _describe(hass, entry, ai, data, stream, slot, view, base, ready)
            except Exception:  # noqa: BLE001 - background task: say what went wrong
                _LOGGER.exception("Best Nest Camera alert: the AI looks failed")
    finally:
        unsub()
        owners = store.get("tag_owner", {})
        if base and owners.get(base["tag"]) == name:
            owners.pop(base["tag"], None)


def _push(level: str) -> dict:
    if level == "critical":   # sounds even when the phone is on silent (iOS)
        return {"interruption-level": "critical", "sound": {"name": "default", "critical": 1, "volume": 1.0}}
    return {"interruption-level": level}


def _camera_name(hass: HomeAssistant, camera: str, stream: str) -> str:
    if camera.startswith("camera.") and (st := hass.states.get(camera)):
        return str(st.attributes.get("friendly_name") or stream)
    return str(hass.data[DOMAIN].get("cameras", {}).get(stream) or stream)


def _event_picture(hass: HomeAssistant, stream: str) -> str | None:
    """Nest's own picture of this event, if it arrived in the last minute (the doorbell's): its snapshot camera."""
    ent = er.async_get(hass).async_get_entity_id("camera", DOMAIN, f"{DOMAIN}_{stream}_snapshot")
    st = hass.states.get(ent) if ent else None
    t = st.attributes.get("event_time") if st else None
    return ent if isinstance(t, (int, float)) and time.time() - t < EVENT_FRESH else None


def _cars(hass: HomeAssistant, entry) -> str:
    cars = str(entry.options.get(CONF_CARS) or "").strip()
    if cars.startswith("input_text.") or cars.startswith("text."):
        st = hass.states.get(cars)
        cars = st.state.strip() if st and st.state not in ("unknown", "unavailable") else ""
    if not cars:
        return ""
    if not cars.endswith((".", "!")):
        cars += "."
    people = "; ".join(
        f"{p.name} {'home' if p.state == 'home' else 'away'} since "
        f"{dt_util.as_local(p.last_changed).strftime('%I:%M %p').lstrip('0')}"
        for p in hass.states.async_all("person"))
    return CARS.format(cars=cars, people=people)


def _yes(v: Any, default: bool) -> bool:
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() == "true"
    return bool(v)


async def _describe(hass: HomeAssistant, entry, ai: str, data: dict[str, Any], stream: str, slot: str, view: str,
                    base: dict, ready: dict[str, asyncio.Future]) -> None:
    """The AI's looks at an alert (the author's own house, tested on its alerts), each a quiet update of the notification:
    1. the alert's frame (and Nest's picture of the event, if fresh): one sentence, and which picture shows it better;
    2. if the subject wasn't visible: the recording's busiest moment, with the yellow box;
    3. with `verify`: nobody on either look (or nothing moved) -> "Probably a false alarm"."""
    camera = _camera_name(hass, data["camera"], stream)
    title, message, secs = data["title"], data["message"], data["seconds"]
    quiet = {**base, "push": QUIET}
    cars = _cars(hass, entry)

    def mine() -> bool:   # still this alert's notification (not taken over by a later alert with the same tag)
        return hass.data[DOMAIN].get("tag_owner", {}).get(base["tag"]) == data.get("_alert")
    # The add-on swaps a small startup frame for a sharper one ~6-10 s in: wait for it (the AI and the update get the
    # full-size picture).
    try:
        await asyncio.wait_for(asyncio.shield(ready["still"]), 11)
    except TimeoutError:
        pass
    # Nest's picture of a doorbell event is saved a few seconds after the event reaches HA: give it a moment.
    picture = _event_picture(hass, stream)
    if not picture and (data.get("nest_media") or _has_event_media(hass, stream)):
        for _ in range(12):
            await asyncio.sleep(0.5)
            if picture := _event_picture(hass, stream):
                break
    attach = [_cam(view)] + ([_cam(picture)] if picture else [])
    prompt = DESCRIBE.format(camera=camera, title=title, message=message, p2=P2 if picture else "",
                             choose=CHOOSE if picture else " ") + cars
    seen = await _ask(hass, ai, "Best Nest Camera alert picture", prompt, STRUCTURE, attach)
    _LOGGER.debug("Best Nest Camera alert %s first look: %s", slot, seen)
    described = str((seen or {}).get("description") or "").strip()
    if described:
        await _log(hass, "Best Nest Camera alert picture", f"{title}: {described}", view)
        if picture and _int((seen or {}).get("show")) == 2:
            # Nest's picture shows the subject better: it becomes the alert's picture (and opens its replay).
            await hass.services.async_call(DOMAIN, "alert_picture", {"slot": int(slot), "source": picture}, blocking=True)
            await asyncio.sleep(2)
        if mine():
            await _notify(hass, data["notify"], title, f"{described}\n{message}".strip(), quiet)
    visible1 = not described or _yes((seen or {}).get("subject_visible"), True)
    motion: dict | None = None
    described2, visible2 = "", False
    if seen is not None and not _yes(seen.get("subject_visible"), True):
        # The first look didn't see the subject: the recording's moment with the largest yellow box.
        try:
            motion = await asyncio.wait_for(asyncio.shield(ready["motion"]), secs + 45)
        except TimeoutError:
            motion = None
        if motion and _yes(motion.get("moved"), False):
            prompt2 = SECOND.format(camera=camera, title=title, message=message, secs=secs,
                                    described=f" (described as: {described})" if described else "") + cars
            seen2 = await _ask(hass, ai, "Best Nest Camera alert second look", prompt2, STRUCTURE2, [
                _cam(view), {"media_content_id": f"media-source://media_source/local/{ROOT}/.alerts/slots/{slot}_motion.jpg",
                             "media_content_type": "image/jpeg"}])
            _LOGGER.debug("Best Nest Camera alert %s second look: %s", slot, seen2)
            described2 = str((seen2 or {}).get("description") or "").strip()
            visible2 = _yes((seen2 or {}).get("subject_visible"), False)
            if visible2 and described2 and described2 != described:
                await _log(hass, "Best Nest Camera alert second look", f"{title}: {described2}", view)
                await hass.services.async_call(DOMAIN, "alert_picture", {"slot": int(slot), "source": "motion"}, blocking=True)
                await asyncio.sleep(2)
                if mine():
                    await _notify(hass, data["notify"], title, f"{described2}\n{message}".strip(), quiet)
    if not data["verify"] or not mine():
        return
    nothing_moved = bool(motion) and not _yes(motion.get("moved"), False)
    if described and not visible1 and not visible2 and (described2 or nothing_moved):
        await _log(hass, "Best Nest Camera alert check", f"{title}: nobody seen on either look, probably a false alarm", view)
        why = " and nothing moved in the recording" if nothing_moved else " or the recording"
        await _notify(hass, data["notify"], "Probably a false alarm",
                      f"{described}\n{camera}: Nest flagged a person, but nobody's in the picture{why}.", quiet)


def _has_event_media(hass: HomeAssistant, stream: str) -> bool:
    """Cameras whose events come with Nest's own picture (doorbells): one has been seen in the last 30 days."""
    ent = er.async_get(hass).async_get_entity_id("camera", DOMAIN, f"{DOMAIN}_{stream}_snapshot")
    st = hass.states.get(ent) if ent else None
    t = st.attributes.get("event_time") if st else None
    return isinstance(t, (int, float)) and time.time() - t < 30 * 86400


def _cam(entity: str) -> dict:
    return {"media_content_id": f"media-source://camera/{entity}", "media_content_type": "image/jpeg"}


def _int(v: Any) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 1


async def _log(hass: HomeAssistant, name: str, message: str, entity_id: str) -> None:
    try:
        await hass.services.async_call("logbook", "log", {"name": name, "message": message, "entity_id": entity_id},
                                       blocking=True)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Best Nest Camera: logbook entry failed: %s", err)


async def _notify(hass: HomeAssistant, targets: list[str], title: str, message: str, extra: dict) -> None:
    """notify.* services, or a script with title/message/data fields (e.g. one that notifies the whole family)."""
    for t in targets:
        domain, _, service = t.partition(".")
        if domain not in ("notify", "script") or not service:
            continue
        try:
            await hass.services.async_call(domain, service, {"title": title, "message": message, "data": extra}, blocking=True)
        except Exception as err:  # noqa: BLE001 - one phone failing shouldn't stop the others
            _LOGGER.warning("Best Nest Camera alert: %s failed: %s", t, err)


async def _ask(hass: HomeAssistant, ai: str, task: str, prompt: str, structure: dict, attach: list) -> dict | None:
    try:
        resp = await hass.services.async_call(
            "ai_task", "generate_data",
            {"task_name": task, "entity_id": ai, "instructions": prompt, "structure": structure, "attachments": attach},
            blocking=True, return_response=True)
    except Exception as err:  # noqa: BLE001 - the alert went out already; the AI is extra
        _LOGGER.warning("Best Nest Camera %s failed: %s", task, err)
        return None
    d = (resp or {}).get("data") if isinstance(resp, dict) else None
    return d if isinstance(d, dict) else None


# ---- quick looks and warm-up (the add-on's footage / warm) ----
LOOK_SCHEMA = vol.Schema({
    vol.Required("camera"): cv.string,
    vol.Required("name"): vol.All(cv.string, vol.Match(r"^[A-Za-z0-9_]{1,60}$")),
    vol.Optional("seconds", default=3): vol.All(vol.Coerce(int), vol.Range(min=1, max=20)),
    vol.Optional("follow", default=True): cv.boolean,   # crop to what moved and follow it
    vol.Optional("nest_media"): cv.string,               # a Nest event's media: that instead of the camera now
    vol.Optional("motion_only", default=False): cv.boolean,   # kept only if something moved
})
WARM_SCHEMA = vol.Schema({
    vol.Required("camera"): cv.string,
    vol.Optional("seconds", default=120): vol.All(vol.Coerce(int), vol.Range(min=10, max=600)),
})


def async_setup_tools(hass: HomeAssistant) -> None:
    """best_nest.quick_look: a few seconds of a camera as a small moving picture (/media/bestnest/.looks/<name>.webp;
    event bestnest_look_ready when it's done). best_nest.warm: start a camera's stream in the background for a while,
    so opening it is instant (doorbells warm up by themselves on a person or a ring)."""
    async def get(path: str, q: dict) -> None:
        try:
            async with async_get_clientsession(hass).get(f"{ADDON_CGI}/{path}?{urllib.parse.urlencode(q)}",
                                                         timeout=aiohttp.ClientTimeout(total=10)) as r:
                await r.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.warning("Best Nest Camera: the add-on didn't answer (%s)", err)

    async def look(call: ServiceCall) -> None:
        stream = await _stream_of(hass, call.data["camera"])
        if stream:
            q = {"src": stream, "name": call.data["name"], "secs": call.data["seconds"]}
            if call.data["follow"]:
                q["crop"] = "follow"
            if str(call.data.get("nest_media", "")).startswith("/api/nest/event_media/"):
                q["nest"] = call.data["nest_media"]
            if call.data["motion_only"]:
                q["mode"] = "motion_only"
            await get("footage", q)

    async def warm(call: ServiceCall) -> None:
        stream = await _stream_of(hass, call.data["camera"])
        if stream:
            await get("warm", {"src": stream, "secs": call.data["seconds"]})

    hass.services.async_register(DOMAIN, "quick_look", look, schema=LOOK_SCHEMA)
    hass.services.async_register(DOMAIN, "warm", warm, schema=WARM_SCHEMA)


# ---- the picture an alert shows ----
PICTURE_SCHEMA = vol.Schema({
    vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
    vol.Required("source"): cv.string,   # "motion" (the recording's busiest moment) or a camera entity (its picture now)
})


def async_setup_picture(hass: HomeAssistant) -> None:
    """best_nest.alert_picture: make an alert view show a better picture than its first frame (and open its replay with
    it): the recording's moment with the most movement, or a camera's picture (e.g. Nest's own snapshot of the event).
    The notification's next update shows it."""
    from homeassistant.components.camera import async_get_image

    from . import _folder

    async def picture(call: ServiceCall) -> None:
        slot, src = f"{call.data['slot']:02d}", call.data["source"]
        slots = os.path.join(_folder(hass), ".alerts", "slots")
        if src == "motion":
            def copy() -> None:
                path = os.path.join(slots, f"{slot}_motion.jpg")
                if os.path.exists(path):
                    with open(path, "rb") as f:
                        data = f.read()
                    _write(os.path.join(slots, f"{slot}_event.jpg"), data)
            await hass.async_add_executor_job(copy)
            return
        try:
            img = await async_get_image(hass, src)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Best Nest Camera alert picture: %s gave no picture (%s)", src, err)
            return
        await hass.async_add_executor_job(_write, os.path.join(slots, f"{slot}_event.jpg"), img.content)

    hass.services.async_register(DOMAIN, "alert_picture", picture, schema=PICTURE_SCHEMA)


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
