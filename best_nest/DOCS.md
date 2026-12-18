# Best Nest Camera

Local event history for Nest cameras. Every person, motion, sound or doorbell event becomes a short clip on your Home
Assistant, with a moving thumbnail that follows what moved. Not affiliated with Google.

## Install the integration too

This app records and streams the cameras; the **Best Nest Camera integration** shows it all (the sidebar page, cards,
alerts). Install it from HACS: search for **Best Nest Camera** (HACS is Settings → Marketplace in Home Assistant 2026.11
and later), download it, restart Home Assistant, then add it under Settings → Devices & services → Add integration.
Keep both on the same version.

## How it works

- The Google Nest integration fires an event for every camera event. Best Nest Camera records that camera for 20 to 90
  seconds through go2rtc (events close together share one clip) and keeps the clips for `keep_days`.
- Files go to `/media/bestnest/<day>/` (Home Assistant's media folder, behind its login).
- No camera streams between events; each recording opens one Nest stream.

## Options

| Option | What it does |
|---|---|
| `go2rtc` | `auto` (default): use a go2rtc already running at `go2rtc_url` (the go2rtc app, Frigate's), else start Best Nest Camera's own patched one. `built_in` / `external`: always one or the other. |
| `go2rtc_config` | Leave empty: Best Nest Camera writes go2rtc's config from your Google Nest integration at each start (every Nest camera, named after it: "Front Yard camera" is `front_yard`). Or the path of your own go2rtc config (e.g. `/homeassistant/go2rtc.yaml`). |
| `go2rtc_url` | Where go2rtc's API is. |
| `record` | `away` (only while nobody is home: `zone.home` is 0), `always`, or `never`. Per camera: the Best Nest Camera integration's options ("Record also while someone is home", "Never record"). |
| `keep_days` | How many days of clips to keep (the oldest go first if the disk gets under 3 GB free). |
| `cameras` | Only if a camera isn't matched by name: `{device: <Nest device name>, stream: <go2rtc stream>}`. |
| `mask_cameras` | Outdoor cameras whose always-moving spots (a tree in the wind) are learned and ignored. |

## The patched go2rtc

go2rtc 1.10.0 by AlexxIT (MIT), with fixes for Nest cameras in `patches/`: reconnecting dropped Nest sessions, keyframe
requests so viewers get a picture quickly, Safari playback, timeouts and retries for Google's API, and a crash guard.
