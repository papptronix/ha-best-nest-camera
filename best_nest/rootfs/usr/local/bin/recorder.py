"""Best Nest Camera recorder: records Nest camera events for the history.

Listens to Home Assistant's `nest_event` (the Google Nest integration fires one for every person, motion, sound and
doorbell event) and, when the add-on's `record` rule allows it, runs history.sh for that camera: a short clip of the
event with its thumbnails (see history.sh for the files).

Cameras: each Nest device is matched to a go2rtc stream by name (the device's name, made lower case with "_" between
words, is the stream's name, or contains it), or by the `cameras` option ({device: <name or device id>, stream}).
Rules: `always`, `away` (only while nobody is home: zone.home is 0), `never`.
"""
import asyncio
import datetime
import json
import os
import re
import time
import subprocess
import sys

import aiohttp

OPTIONS = "/data/options.json"
WS = "ws://supervisor/core/websocket"
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
HISTORY = "/usr/local/bin/history.sh"
KINDS = {"camera_person": "person", "camera_motion": "motion", "camera_sound": "sound", "doorbell_chime": "ring"}
STREET = re.compile(r"sidewalk|street|road", re.I)  # zones that say least: the most specific other zone wins
REPEAT_S = 300  # the same Nest event (id + kind) seen again within this long is the same event
WARM_GAP_S = 60  # one doorbell warm-up per visit: a visit sends 2-3 events, and each extra warm-up costs keyframes
ROOT = os.environ.get("BN_ROOT", "/media/bestnest")
# For the Best Nest Camera integration and its card (they read these; the add-on writes them): which camera each stream is,
# and the Nest zone names behind the zone slugs in the file names.
CAMERAS_FILE = os.path.join(ROOT, ".cameras.json")
ZONES_FILE = os.path.join(ROOT, ".zones.json")
DEVICES_FILE = os.path.join(ROOT, ".devices.json")  # stream -> Home Assistant device id (the card's live view)
# Per camera (the integration writes it from its options, 2026-12-06): {"cameras": {stream: "always" | "away" | "never"}};
# a camera not listed follows the add-on's `record` option.
RECORD_FILE = os.path.join(ROOT, ".record.json")


def write_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError as e:
        log(f"couldn't write {path}: {e}")


def log(*a):
    print(datetime.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")


def zone_slug(z):
    return re.sub(r"[^A-Za-z0-9]+", "-", z).strip("-")[:40]


def match_stream(device_name, streams):
    """The go2rtc stream for a Nest device name, or None. "Front Yard camera" -> front_yard; "Front Yard doorbell" ->
    doorbell (the name's last part wins when it holds two stream names); "Familyroom camera" -> family_room (spaces and
    underscores don't count)."""
    name = re.sub(r"_(camera|cam)$", "", slug(device_name))
    flat = name.replace("_", "")
    for s in streams:
        if s == name or s.replace("_", "") == flat:
            return s
    inside = [s for s in streams if re.search(rf"(^|_){re.escape(s)}(_|$)", name)]
    if len(inside) > 1:
        inside = [s for s in inside if name.endswith(s)]
    return inside[0] if len(inside) == 1 else None


class Recorder:
    def __init__(self, opts):
        self.opts = opts
        self.rule = opts.get("record", "away")
        self.keep = int(opts.get("keep_days", 14))
        self.go2rtc = opts.get("go2rtc_url", "http://127.0.0.1:1984").rstrip("/")
        self.streams = {}   # Nest device id -> go2rtc stream
        self.home = None    # zone.home: people at home ("0" = nobody)
        self.seen = {}      # (event id, kind) -> when, for repeats
        self.media = set()  # event ids whose Nest clip was already asked for
        self.warmed = {}    # stream -> when its last warm-up started
        self.unmatched = set()
        try:
            self.zones = json.load(open(ZONES_FILE))
        except (OSError, ValueError):
            self.zones = {}
        self.n = 0
        self.pending = {}
        self.zone_sub = None
        # door_triggers: a door sensor opening or a lock unlocking records the camera that shows that door
        self.doors = {d["entity"]: d for d in opts.get("door_triggers") or [] if d.get("entity") and d.get("stream")}
        self.door_sub = None
        self.door_state = {}

    async def call(self, **msg):
        self.n += 1
        fut = asyncio.get_running_loop().create_future()
        self.pending[self.n] = fut
        await self.ws.send_json({"id": self.n, **msg})
        return await asyncio.wait_for(fut, 30)

    async def load_cameras(self):
        """Nest devices -> go2rtc streams (by name, or the `cameras` option)."""
        try:
            async with self.http.get(f"{self.go2rtc}/api/streams", timeout=aiohttp.ClientTimeout(total=10)) as r:
                streams = set((await r.json()).keys())
        except Exception as e:  # noqa: BLE001
            log(f"go2rtc not reachable at {self.go2rtc} ({e}); trying again in a minute")
            return False
        devices = await self.call(type="config/device_registry/list")
        nest = [d for d in devices.get("result") or [] if any(i[0] == "nest" for i in d.get("identifiers") or [])]
        by_name = {}
        for d in nest:
            for n in (d.get("name_by_user"), d.get("name")):
                if n:
                    by_name[n.lower()] = d["id"]
        out = {}
        for c in self.opts.get("cameras") or []:
            dev = c.get("device", "")
            did = dev if any(d["id"] == dev for d in nest) else by_name.get(dev.lower())
            if did and c.get("stream") in streams:
                out[did] = c["stream"]
            else:
                log(f"cameras option: no Nest device '{dev}' or no go2rtc stream '{c.get('stream')}'")
        for d in nest:
            if d["id"] in out:
                continue
            pick = match_stream(d.get("name_by_user") or d.get("name"), streams)
            if pick:
                out[d["id"]] = pick
        names = {d["id"]: d.get("name_by_user") or d.get("name") for d in nest}
        if out != self.streams:
            log("cameras:", ", ".join(f"{names.get(k, k)} -> {v}" for k, v in sorted(out.items(), key=lambda x: x[1])) or "none")
            missing = [names[d["id"]] for d in nest if d["id"] not in out
                       and re.search(r"cam|doorbell", d.get("model") or "", re.I)]
            if missing:
                log("Nest cameras without a go2rtc stream (set them in the cameras option):", ", ".join(missing))
        self.streams = out
        write_json(CAMERAS_FILE, {v: names.get(k, v) for k, v in out.items()} if out else {})
        write_json(DEVICES_FILE, {v: k for k, v in out.items()})
        return True

    def rule_for(self, stream):
        """This camera's rule: from RECORD_FILE (re-read when it changes), else the add-on's `record` option."""
        try:
            m = os.path.getmtime(RECORD_FILE)
            if m != getattr(self, "_rec_m", None):
                self._rec_m = m
                with open(RECORD_FILE) as f:
                    cams = (json.load(f) or {}).get("cameras") or {}
                self._rec = {k: v for k, v in cams.items() if v in ("always", "away", "never")}
                log("per-camera recording:", ", ".join(f"{k} {v}" for k, v in sorted(self._rec.items())) or "none")
        except (OSError, ValueError, AttributeError):
            self._rec_m, self._rec = None, {}
        return self._rec.get(stream, self.rule) if stream else self.rule

    def allowed(self, stream=None):
        rule = self.rule_for(stream)
        if rule == "never":
            return False
        if rule == "always":
            return True
        return self.home == "0"

    def side_jobs(self, stream, kind, data):
        """Whatever the rule: a doorbell's stream starts warm on a person or a ring (opening it is then instant), and
        Nest's own picture of an event becomes the camera's poster (event_still.sh, when newer than the poster)."""
        att = data.get("attachment") if isinstance(data.get("attachment"), dict) else {}
        media = att.get("video") or att.get("image") or ""
        run = lambda *a: subprocess.Popen(list(a), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, start_new_session=True)
        if self.opts.get("warm_doorbell", True) and "doorbell" in stream and kind in ("person", "ring"):
            # Not again within a minute: the early copy of an event, Nest's own a few seconds later and its repeat when
            # the clip is ready would each restart the warm-up, and every restart makes the doorbell send extra
            # keyframes over its Wi-Fi. Not an id match: a visit that starts as motion becomes a person only later.
            now = time.monotonic()
            if now - self.warmed.get(stream, -WARM_GAP_S) >= WARM_GAP_S:
                self.warmed[stream] = now
                run("/usr/local/bin/warm.sh", stream, "120")
        if str(media).startswith("/api/nest/event_media/"):
            try:
                t = int(datetime.datetime.fromisoformat(str(data.get("timestamp"))).timestamp())
            except (TypeError, ValueError):
                t = int(datetime.datetime.now().timestamp())
            run("/usr/local/bin/event_still.sh", stream, media, str(t))

    def on_nest_event(self, data):
        kind = KINDS.get(data.get("type", ""))
        stream = self.streams.get(data.get("device_id", ""))
        if not kind:
            return
        if stream:
            self.side_jobs(stream, kind, data)
        if not stream:
            if data.get("device_id") not in self.unmatched:
                self.unmatched.add(data.get("device_id"))
                log(f"event from a Nest device with no stream ({data.get('device_id')}): not recorded")
            return
        if not self.allowed(stream):
            return
        eid = re.sub(r"[^A-Za-z0-9]", "", str(data.get("nest_event_id") or ""))[:80]
        att = data.get("attachment") if isinstance(data.get("attachment"), dict) else {}
        media = att.get("video") or ""
        if not str(media).startswith("/api/nest/event_media/"):
            media = ""
        now = datetime.datetime.now().timestamp()
        for k, t in list(self.seen.items()):
            if now - t > REPEAT_S:
                del self.seen[k]
        mode = ""
        if eid and (eid, kind) in self.seen:
            # The same event again (Nest repeats an event when its clip is ready): only add Nest's clip, once.
            if not media or eid in self.media:
                return
            mode = "nest"
        if eid:
            self.seen[(eid, kind)] = now
        if media:
            self.media.add(eid)
        try:
            t = int(datetime.datetime.fromisoformat(str(data.get("timestamp"))).timestamp())
        except (TypeError, ValueError):
            t = int(now)
        zones = [z for z in data.get("zones") or [] if z]
        best = ([z for z in zones if not STREET.search(z)] + zones or ["-"])[0]
        z = zone_slug(best) if best != "-" else "-"
        new = {zone_slug(n): n for n in zones if zone_slug(n) and self.zones.get(zone_slug(n)) != n}
        if new:
            self.zones.update(new)
            write_json(ZONES_FILE, self.zones)
        log(f"record {stream}: {kind}{' (Nest clip)' if mode else ''} zone {best}")
        subprocess.Popen([HISTORY, stream, str(t), kind, z, eid, media or "-", mode, str(self.keep)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)

    def on_door(self, entity, old, new):
        """A door opening or a lock unlocking: record the camera that shows it (kind open / unlock, zone
        "D-<door name>": the history card shows "Front door unlocked"). A lock entity: locked -> unlocked; a binary
        sensor: off -> on (for a lock's binary sensor, on = unlocked: set kind unlock)."""
        d = self.doors[entity]
        if entity.startswith("lock."):
            kind = "unlock" if old == "locked" and new == "unlocked" else None
        else:
            kind = (d.get("kind") or "open") if old == "off" and new == "on" else None
        stream = d["stream"]
        if not kind or not self.allowed(stream):
            return
        log(f"record {stream}: {kind} ({d.get('name') or entity})")
        subprocess.Popen([HISTORY, stream, str(int(datetime.datetime.now().timestamp())), kind,
                          "D-" + zone_slug(d.get("name") or entity), "", "-", "", str(self.keep)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)

    async def reader(self):
        async for m in self.ws:
            if m.type != aiohttp.WSMsgType.TEXT:
                break
            msg = json.loads(m.data)
            for one in msg if isinstance(msg, list) else [msg]:
                if one.get("type") == "result" and one.get("id") in self.pending:
                    self.pending.pop(one["id"]).set_result(one)
                elif one.get("type") == "event" and one.get("id") == self.door_sub:
                    ev = one.get("event") or {}
                    for e, st in (ev.get("a") or {}).items():
                        self.door_state[e] = st.get("s")
                    for e, ch in (ev.get("c") or {}).items():
                        new = (ch.get("+") or {}).get("s")
                        if new is not None:
                            self.on_door(e, self.door_state.get(e), new)
                            self.door_state[e] = new
                elif one.get("type") == "event" and one.get("id") == self.zone_sub:
                    # subscribe_entities (zone.home only): {"a": {id: {"s": ...}}} at first, then {"c": {id: {"+": {"s": ...}}}}
                    ev = one.get("event") or {}
                    for e, st in (ev.get("a") or {}).items():
                        if e == "zone.home":
                            self.home = st.get("s")
                    for e, ch in (ev.get("c") or {}).items():
                        if e == "zone.home" and "s" in (ch.get("+") or {}):
                            self.home = ch["+"]["s"]
                elif one.get("type") == "event":
                    ev = one.get("event") or {}
                    et, data = ev.get("event_type"), ev.get("data") or {}
                    if et == "nest_event":
                        self.on_nest_event(data)
                    elif et == "device_registry_updated":
                        asyncio.get_running_loop().create_task(self.load_cameras())
        raise ConnectionError("Home Assistant closed the connection")

    async def run(self):
        async with aiohttp.ClientSession() as self.http:
            async with self.http.ws_connect(WS, heartbeat=30, max_msg_size=0) as self.ws:
                await self.ws.receive_json()
                await self.ws.send_json({"type": "auth", "access_token": TOKEN})
                if (await self.ws.receive_json()).get("type") != "auth_ok":
                    raise SystemExit("Home Assistant refused the add-on's token")
                task = asyncio.get_running_loop().create_task(self.reader())
                self.zone_sub = self.n + 1
                await self.call(type="subscribe_entities", entity_ids=["zone.home"])  # who's home, for the "away" rule
                if self.doors:
                    self.door_sub = self.n + 1
                    await self.call(type="subscribe_entities", entity_ids=list(self.doors))
                for et in ("nest_event", "device_registry_updated"):
                    await self.call(type="subscribe_events", event_type=et)
                while not await self.load_cameras():
                    await asyncio.sleep(60)
                log(f"recording rule: {self.rule}; keeping {self.keep} days; people home: {self.home}")
                # Until Home Assistant closes the connection (a restart): then run.sh starts this again at once.
                # (A plain 10-minute sleep here left it deaf for up to 10 minutes after every HA restart.)
                while True:
                    done, _ = await asyncio.wait({task}, timeout=600)
                    if done:
                        break
                    await self.load_cameras()  # streams added in go2rtc.yaml since
                await task


def main():
    opts = json.load(open(OPTIONS)) if os.path.exists(OPTIONS) else {}
    asyncio.run(Recorder(opts).run())


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        log("stopped:", e)
        sys.exit(1)
