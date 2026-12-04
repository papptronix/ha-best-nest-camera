"""Writes go2rtc's config from Home Assistant's Google Nest integration, so nobody has to write one by hand.

Reads (read-only) Home Assistant's saved settings in /homeassistant/.storage:
  core.config_entries      the Nest entry: Device Access project id, refresh token, which app credentials it uses
  application_credentials  that app's client id and secret
  core.device_registry     the Nest devices (identifier enterprises/<project>/devices/<id>) and their names
  core.entity_registry     which of them have a camera
and writes /data/go2rtc.yaml (only this add-on can read it): one stream per Nest camera, named after the camera
("Front Yard camera" -> front_yard). go2rtc's API listens on this machine only; WebRTC on port 8555 for live viewing.
Exit code 0 = written; 1 = no Nest integration or no cameras found (go2rtc then has nothing to stream).
Usage: nestconfig.py [output path]
"""
import json
import os
import re
import sys
import urllib.parse

STORE = "/homeassistant/.storage"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/data/go2rtc.yaml"


def load(name):
    with open(os.path.join(STORE, name)) as f:
        return json.load(f)["data"]


def stream_name(device_name):
    s = re.sub(r"[^a-z0-9]+", "_", (device_name or "").lower()).strip("_")
    return re.sub(r"_(camera|cam)$", "", s) or "camera"


def main():
    try:
        entries = load("core.config_entries")["entries"]
        creds = load("application_credentials").get("items", [])
        devices = load("core.device_registry")["devices"]
        entities = load("core.entity_registry")["entities"]
    except (OSError, KeyError, ValueError) as e:
        print(f"nestconfig: can't read Home Assistant's settings ({e})")
        return 1
    nest = [e for e in entries if e.get("domain") == "nest" and not e.get("disabled_by")]
    if not nest:
        print("nestconfig: the Google Nest integration isn't set up in Home Assistant")
        return 1
    streams = {}
    for entry in nest:
        d = entry.get("data") or {}
        refresh = (d.get("token") or {}).get("refresh_token")
        project = d.get("project_id")
        cred = next((c for c in creds if c.get("id") == d.get("auth_implementation")), None)
        if not (refresh and project and cred):
            print("nestconfig: the Nest entry has no login or app credentials (set it up again in Home Assistant)")
            continue
        cams = {e.get("device_id") for e in entities
                if e.get("platform") == "nest" and e.get("entity_id", "").startswith("camera.") and not e.get("disabled_by")}
        for dev in devices:
            # which integration entry the device belongs to: config_entries (older Home Assistant) or
            # config_entry_id / primary_config_entry (2026.11 and later)
            owners = set(dev.get("config_entries") or []) | {dev.get("config_entry_id"), dev.get("primary_config_entry")}
            if dev["id"] not in cams or entry["entry_id"] not in owners:
                continue
            ident = next((i[1] for i in dev.get("identifiers") or [] if i[0] == "nest"), "")
            if "/devices/" not in ident:
                continue
            name, n = stream_name(dev.get("name_by_user") or dev.get("name")), 2
            base = name
            while name in streams:
                name, n = f"{base}_{n}", n + 1
            q = urllib.parse.urlencode({"client_id": cred["client_id"], "client_secret": cred["client_secret"],
                                        "refresh_token": refresh, "project_id": project,
                                        "device_id": ident.rsplit("/", 1)[1]})
            streams[name] = f"nest:?{q}"
    if not streams:
        print("nestconfig: no Nest cameras found")
        return 1
    lines = ["# Written by the Best Nest Camera add-on from Home Assistant's Google Nest integration at each start. Holds your",
             "# Nest login: don't share it. To use your own go2rtc config instead, set the add-on's go2rtc_config option.",
             "api:", '  listen: "127.0.0.1:1984"', "rtsp:", '  listen: "127.0.0.1:8554"', "webrtc:", '  listen: ":8555"',
             "streams:"]
    lines += [f"  {k}: {json.dumps(v)}" for k, v in sorted(streams.items())]
    # An MJPEG transcode of each camera for the alert views (live inside the notification and the recording behind it)
    lines += [f'  {k}_mjpeg: "ffmpeg:{k}#video=mjpeg#height=540#raw=-r 10 -q:v 9#input=rtsp_alert"' for k in sorted(streams)]
    # go2rtc's default RTSP input has -fflags nobuffer, which drops the keyframe ffmpeg probed: the first JPEG then
    # waited for the next keyframe (3-10 s)
    lines += ["ffmpeg:", '  rtsp_alert: "-flags low_delay -fpsprobesize 0 -timeout {timeout} -user_agent go2rtc/ffmpeg '
              '-rtsp_flags prefer_tcp -i {input}"']
    old = os.umask(0o077)  # only this add-on can read it
    try:
        tmp = OUT + ".tmp"
        with open(tmp, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, OUT)
    finally:
        os.umask(old)
    print(f"nestconfig: {len(streams)} Nest camera(s): {', '.join(sorted(streams))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
