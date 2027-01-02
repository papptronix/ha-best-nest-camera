<img src="docs/banner.png" alt="Best Nest Camera" width="100%">

[![Release](https://img.shields.io/github/v/release/papptronix/ha-best-nest-camera?color=c8922a&label=release)](https://github.com/papptronix/ha-best-nest-camera/releases/latest)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.1%2B-41BDF5?logo=homeassistant&logoColor=white)](https://www.home-assistant.io/)
[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5?logo=homeassistantcommunitystore&logoColor=white)](https://my.home-assistant.io/redirect/hacs_repository/?owner=papptronix&repository=ha-best-nest-camera&category=integration)
[![License: MIT](https://img.shields.io/github/license/papptronix/ha-best-nest-camera?color=c8922a)](LICENSE)

[![hassfest](https://github.com/papptronix/ha-best-nest-camera/actions/workflows/hassfest.yml/badge.svg)](https://github.com/papptronix/ha-best-nest-camera/actions/workflows/hassfest.yml)
[![HACS validation](https://github.com/papptronix/ha-best-nest-camera/actions/workflows/hacs.yml/badge.svg)](https://github.com/papptronix/ha-best-nest-camera/actions/workflows/hacs.yml)
[![Add-on lint](https://github.com/papptronix/ha-best-nest-camera/actions/workflows/addon.yml/badge.svg)](https://github.com/papptronix/ha-best-nest-camera/actions/workflows/addon.yml)

**Your Nest cameras. The best integration.** Local event history, a Nest-app-style timeline, smart alerts that play live, and
streams that keep working, all inside Home Assistant.

*Want more than just a live view of your Nest cameras in Home Assistant? This is the package for you.*

<p align="center"><img src="docs/screens.png" alt="Best Nest Camera on three phones: the Outside tab live, a doorbell alert pressed and held (live picture, the AI's description of a delivery, Respond and snooze buttons), and that delivery on the doorbell's page with a box following the driver, the Respond button and the AI search button" width="800"></p>

## Why Best Nest Camera

- 🎬 **Every event, recorded at home.** Person, motion, sound, doorbell ring: each one becomes a short clip on your Home Assistant. No subscription needed for the history.
- 🖼️ **A history like the Nest app.** Day picker, filters by camera, type and zone, and moving thumbnails that zoom in on what moved.
- 🟨 **See the motion at a glance.** A yellow box follows whatever moved while a clip plays.
- 🚨 **Alerts that play live.** Press and hold a notification: the camera live for the first seconds, then the event's recording with the box.
- 🚪 **Answer the door.** A doorbell's alert and its page have **Respond**, which opens the Google Home app and its Quick Responses. A ring right after a person alert replaces that alert instead of buzzing twice.
- 🔔 **Critical when it matters.** Alert rules for while you're away and overnight: a person in the yard or a door opening can come through as a **critical** alert, even on silent or in a Focus. The front (deliveries) stays time-sensitive. Alerts and package notes have **Snooze 5 min / 15 min / 1 hour**, **It's me**, and a one-tap reset.
- 🤖 **AI that checks for you** (optional). "A courier leaves a box at the door." And when it's just rain on the lens, the alert quietly becomes "Probably a false alarm".
- 🕒 **A camera timeline card.** The latest events across all your cameras, with an unread count and one-line AI captions.
- 🗺️ **Who was where, at a glance.** A map card puts a bubble on a picture of your home wherever a camera just saw someone, playing that moment. Tap it for the recording.
- 📶 **Streams that keep working.** A patched go2rtc (1.10.0) that fixes dropped Nest streams, slow starts and Safari playback.
- 🚦 **Careful with Google's stream limit.** Google allows only 10 camera commands a minute for your whole home (shared with Home Assistant's own Nest integration), and going over leaves cameras stuck. Best Nest Camera keeps under it: **the camera you open goes first**, with turns kept free for it, a camera you just left runs on for a minute so coming back is instant, and one that has to wait starts within about a minute instead of failing.
- 🌳 **Ignores the tree in the wind.** Learns the spots on each outdoor camera that are always moving.
- ⚡ **Set up in minutes.** It reads your cameras from Home Assistant's Google Nest integration: no config files.
- 🔒 **Private.** Clips stay on your Home Assistant, behind its login. Nothing leaves unless you turn on an AI feature.

<p align="center"><img src="docs/timeline.gif" alt="The camera timeline card: the garage door opening, a delivery at the doorbell, a car driving past, two people walking a dog, a hooded delivery and the backyard with no one there, each with its moving picture, a one-line AI caption and a dot on the three you haven't seen" width="800"></p>

<p align="center"><img src="docs/features.png" alt="More inside: the History tab with filters by camera, event and zone; the camera timeline with AI captions; the package watch notification; the security controls; alert rule presets; and the patched go2rtc 1.10.0 for steady Nest streams, kept under Google's 10 commands a minute" width="800"></p>

<p align="center"><img src="docs/motion-box.gif" alt="A doorbell recording playing with a yellow box following the delivery driver" width="480"></p>

<p align="center"><img src="docs/map-card.gif" alt="The map card on a drawn floor plan: a new bubble at the front yard camera, the dimmed last-person bubble at the doorbell, and its recording playing with the yellow box" width="800"></p>

*Not affiliated with Google. "Nest" is a trademark of Google LLC.*

## How it works

Best Nest Camera has two parts that work together:

- **The app** (an add-on before Home Assistant 2026.2) runs the cameras. It streams them through a patched [go2rtc](https://github.com/AlexxIT/go2rtc),
  and whenever a Nest camera reports an event it records that camera for 20-90 seconds. Events close together share
  one clip, like a Nest event session. Each clip gets a thumbnail, a moving preview and a track of where things moved.
- **The integration** shows it all: a **Best Nest Camera** page in the sidebar, cards for your dashboards, alert actions,
  sensors and a picture of each camera.

No camera streams between events, so it doesn't use your internet or Google's stream limits all the time.

## What you need

- Home Assistant OS or Supervised, 2026.1 or later (the app part needs the Supervisor; Home Assistant Container has no apps)
- [HACS](https://hacs.xyz/) (built into Home Assistant 2026.11 and later as **Marketplace**)
- The [Google Nest integration](https://www.home-assistant.io/integrations/nest/) set up with your cameras
- Optional: an AI provider with an AI task (OpenAI, Anthropic, Google Gemini, Ollama...) for descriptions and captions

## Install (about 5 minutes)

Best Nest Camera comes in two parts from this one repository, and you need both: the **app** (called an add-on
before Home Assistant 2026.2) from the app store, and the **integration** from HACS.

1. **Install the app.** [![Add the repository to the app store](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fpapptronix%2Fha-best-nest-camera)
   then open **Best Nest Camera** in the store, **Install** it and **Start** it. It finds your Nest cameras by itself.
   By hand: Settings → Apps → App store (Settings → Add-ons → Add-on store before 2026.2) → ⋮ → Repositories, add
   `https://github.com/papptronix/ha-best-nest-camera`, then find Best Nest Camera in the list.
2. **Install the integration.** [![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=papptronix&repository=ha-best-nest-camera&category=integration)
   then **Download**. By hand: open HACS (Settings → Marketplace in 2026.11 and later), search for
   **Best Nest Camera** and download it. Best Nest Camera is in the HACS default list: no custom repository needed.
3. **Restart Home Assistant** (Settings → System → the power button at the top right → Restart Home Assistant), so it loads the integration.
4. **Add the integration.** [![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=best_nest)
   or Settings → Devices & services → Add integration → **Best Nest Camera**.
5. **Done.** Open **Best Nest Camera** in the sidebar. Clips appear as your cameras see things.

**Updates:** the app and the integration share one version number; update both together, the app from the app store
and the integration from HACS (then restart Home Assistant).

---

## Using it

### The history page

The **Best Nest Camera** page in the sidebar has your cameras and their history:

- **Camera tabs**: your cameras live, each with its last event ("Last: Person · 6:32 PM · 12 min ago"). By default one
  "Cameras" tab and a "Doorbell" tab; set your own in the integration's options (Camera tabs, below).
- **A camera**: tap it to watch it live with its own events below and the filter open. The picture carries on from
  the tab, with no second stream. A tab with one camera opens straight into it.
- **History**: every camera's events, newest first ("Person · Front door", "3:06 PM · 17 sec"), from today back
  through the older days as you scroll. An event is listed the moment it starts recording ("Recording…"; tap it for that camera live), and gets its picture and clip when they're ready. Tap one to play it with the yellow box. Filter by camera, by type (people,
  doorbell, motion and sound, doors) or by zone, so passers-by on the street can be hidden. On a phone, swipe a camera's picture down to go back. On a screen that is wide for its height (a phone on its side, an unfolded one, a tablet) a doorbell's tall picture stands beside its events, as large as the page allows. Pull the list down to load
  clips recorded since you opened it.

You can also put the history on any dashboard:

```yaml
type: custom:best-nest-history-card
```

### The timeline card

The latest events across all cameras, with a dot on new ones and **Mark as seen**. Tap an event to open it.
Each picture moves, zoomed in on what moved (the animation near the top of this page is this card).

```yaml
type: custom:best-nest-timeline-card
max: 6
```

With an AI task chosen in Best Nest Camera's options, person and doorbell events get a one-line caption.

### Alerts

`best_nest.send_alert` sends a notification with the camera's **alert view**: live for the first seconds, then the
alert's recording with the box. Use it in any automation:

```yaml
action: best_nest.send_alert
data:
  camera: front_yard                # the camera's stream, or its Nest camera entity
  title: Person at the front door
  notify: [notify.mobile_app_my_phone]
  critical: false                   # true: sounds even on silent (iOS)
  describe: true                    # AI description (needs an AI task in the options)
  url: /best-nest                   # where tapping opens
  data:                             # anything else for the notification, e.g. buttons
    actions:
      - action: SNOOZE
        title: Snooze 15 min
```

With `describe` on, the AI's description replaces the text a few seconds later. If the AI sees nobody, it looks again
at the recording's busiest moment; if that shows nobody either, the alert becomes **Probably a false alarm**.

### Alert rules

Best Nest Camera can decide the alerts itself: which camera alerts when, how loudly, and with which buttons. Start from a
ready-made set (Settings → Devices & services → Best Nest Camera → Configure → **Start the alert rules from**), pick which
cameras watch the front, the yard and the inside, and your door and motion sensors:

| Starting point | What you get |
|---|---|
| Away alerts | While nobody's home: yard and inside **critical**, the front time-sensitive (deliveries, gardeners), doors opened |
| Away + overnight | + at night while you're home: yard critical (held back if a door was just used: probably one of you), the front time-sensitive with **Snooze 5 min / 15 min / 1 hour / 3 hours** |
| Everything | + yard alerts in the evening, and **someone walking around the house** (a person on two sides within 3 minutes) |

These are the author's own house rules, made generic. They're written into the options as YAML, so you can change
anything afterwards. A rule:

```yaml
- id: yard_away
  cameras: [backyard, side_yard]      # Best Nest Camera's camera names
  zones: {side_yard: [Side]}          # optional: only these Nest zones count
  events: [person]                    # person, motion, sound, ring
  entities: []                        # or sensors: binary sensors turning on, event entities
  when: [away]                        # away, home, night, vacation (any of them)
  conditions: ["{{ now().hour >= 20 }}"]   # optional templates, all true
  level: critical                     # critical, time-sensitive, active, passive (or a template)
  quiet_when: "{{ ... }}"             # held back (e.g. a door was just used)
  soften_when: "{{ ... }}"            # critical becomes time-sensitive
  message: "{{ camera_name }} · Nobody's home"
  buttons: [reset, snooze]            # reset; its_me (all alerts, 15 min); snooze: this rule 5 min / 15 min / 1 hour;
                                      # respond: doorbells only, opens the Google Home app (Quick Responses)
  snooze_for: [5, 15, 60]             # optional: the snooze button's choices, in minutes (snooze_hours: [3] adds hours)
  cooldown: 5                         # minutes
```

**Respond** (a doorbell's alerts, and a button on the doorbell's page) opens the Google Home app, where the doorbell's
Quick Responses and talk are: Google's camera API only sends sound out (it refuses an offer to send audio in), so Best
Nest can't play them itself. The setting `respond_url` (default `https://home.google.com/home-app/`, a link the Google Home app opens) changes where it goes; `""` hides it.

Every alert from a rule with `snooze` has **Snooze 5 min / 15 min / 1 hour** buttons: they mute that rule only (a
doorbell ring still comes through), not your other alerts. **It's me** mutes all of them for 15 minutes.

Templates can use `camera`, `camera_name`, `event`, `zone`, `event_title`, `entity_id`, `entity_name`, and `away`,
`home`, `night`, `vacation`, `snoozed`. The settings say who's home (`presence`, default `zone.home`; `guest`), what
counts as `night` (a template) and who gets the alerts (`notify`).

Switches and buttons: **Alerts disarmed** (re-arms itself when someone arrives or leaves, and at 6 AM), **Vacation
mode**, **AI alert descriptions**, **AI false-alarm check**, **Snooze alerts 15 min**, **Reset away alert**.
`sensor.bestnest_security` says what's on: Disarmed, Guest home, Vacation, Away, Night or Home. Every rule that
triggers fires the event `bestnest_alerted` (`rule`, `sent`, `level`, ...), so your own automations can turn on
lights or sirens, even when the notification itself was held back.

### The camera card

```yaml
type: custom:best-nest-camera-card
camera: front_yard        # Best Nest Camera's name for the camera
name: Front yard          # optional
```

It shows the camera's last picture with "Snapshot · 9:41 PM" until the stream starts, then "● LIVE", in the camera's
own shape from the start (no jump when the video arrives). Grey or frozen frames are never passed off as live: the
snapshot and a spinner show instead, and a stream frozen for 12 seconds reconnects. It starts WebRTC alone (an MSE
fallback only when that fails), has a history button (a tap on the video does the same), and on an iPhone its full
screen has pinch zoom. It uses the [WebRTC Camera card](https://github.com/AlexxIT/WebRTC) when it's installed (best),
else Home Assistant's own live view.

### The map card

Bubbles on a picture of your home (a floor plan, a drawing, an aerial photo) wherever a camera saw someone:

```yaml
type: custom:best-nest-map-card
image: /local/my-house.png        # optional
cameras:                          # where each camera is, in % of the picture (x from the left, y from the top)
  doorbell:   {x: 48, y: 88}
  front_yard: {x: 30, y: 95, name: Front}
  backyard:   {x: 55, y: 6}
minutes: 10                       # optional: how long a new bubble stays big
max: 8                            # optional: at most this many bubbles
```

- A camera that saw a person or a ring (or someone on the street) in the last 10 minutes gets a bubble playing that
  moment's moving picture, zoomed in on what moved, with how long ago.
- After that, the last person each camera saw stays as a smaller, dimmed bubble with the time, until someone gets home,
  you tap "Mark as seen", or a night starts with people home.
- Tap a bubble: the recording with the yellow box following what moved, and the AI caption. Tap a camera: live.
- Without an `image`, the bubbles sit in a row, and the card only shows when a camera has something to show.

The bubbles come from the timeline, so they appear for what the timeline keeps: while you're away or asleep.

### AI watches

With an AI task in the options, set in the alert settings:

```yaml
package: {camera: doorbell, door: binary_sensor.front_door_lock, notify: [notify.mobile_app_my_phone], every: 30}
garage: {camera: garage, door: binary_sensor.garage_door, notify: [notify.mobile_app_my_phone]}
```

- **Package at the door**: someone at the door who looks like a courier → a look at the porch 90 seconds later; a
  package there turns on `binary_sensor.bestnest_package_at_the_door` and sends a quiet note with the picture. Each look is
  compared with the one before it, so a second or third package is news too, not only the first. It notices
  when it's picked up (and tells you if nobody opened the door), and reminds you after dark if it's still there. With
  `every` set it also checks for itself while a package is there, home or away: 3 minutes after it came, then less and
  less often, every 30 minutes at the latest. So a door sensor that missed you taking it in doesn't matter.
  Nest doesn't report everyone: with `every: 30` the porch never goes unseen for more than 30 minutes by daylight while
  nobody is home, nor for more than 2 hours after dark (`every_night`, in minutes; 0 = not at night). It tells you what
  came and between which times, and catches up by itself after Home Assistant or your internet was down. Each look is
  3 seconds of video; Home Assistant compares it with the last one itself, and asks your AI only when something changed.
  Leave `every` out for a doorbell that runs on its battery alone.
- **Garage left open**: someone leaves while the garage door is open and it's still open 2 minutes later → a note
  written by the AI from a look inside: who left, when, and which of your cars are still there.

Both watches' notes have **Snooze 5 min / 15 min / 1 hour**: that watch's notes are muted that long.

### Timeline extras

While you're away or asleep (the alert settings' `away` / `night`), people and doorbell rings get a timeline entry at
once with a 3-second **quick look** that zooms in on what moved, doors too (`doors: {entity: {name, cameras}}`), each
with an AI caption. People outside the zones that count (`zones: {front_yard: [Front - Close]}`, e.g. on the street)
get only a look, kept 30 minutes; with `passers: false` not even that. The last person each camera saw stays as `camera.bestnest_<camera>_last_person` until
someone gets home. Actions: `best_nest.mark_seen`.

### Other actions

| Action | What it does |
|---|---|
| `best_nest.quick_look` | A few seconds of a camera as a small moving picture (`media/bestnest/.looks/<name>.webp`), cropped to what moved |
| `best_nest.warm` | Starts a camera's stream in the background, so opening it is instant (doorbells warm up by themselves on a person or a ring) |
| `best_nest.alert_picture` | Gives an alert a better picture: the recording's busiest moment, or another camera's picture |

### Entities

| Entity | What it is |
|---|---|
| `sensor.bestnest_last_event` | When the last clip was saved (and which camera); `recording`: what is being recorded right now |
| `sensor.bestnest_timeline` | How many events are new since "Mark as seen"; the latest ones in its attributes |
| `camera.bestnest_<camera>_snapshot` | Each camera's latest picture, a poster while a live stream starts (`snapshot_time` attribute) |
| `camera.bestnest_<camera>_last_person` | The last person the camera saw while you were away or asleep (a moving picture) |
| `camera.bestnest_alert_view_01...` | The alert views (hidden; the notifications use them) |
| `sensor.bestnest_security` | Which alerts are on: Disarmed, Guest home, Vacation, Away, Night, Home |
| `switch.bestnest_alerts_disarmed`, `switch.bestnest_vacation_mode`, `switch.bestnest_ai_alert_descriptions`, `switch.bestnest_ai_false_alarm_check` | The alert switches |
| `button.bestnest_snooze_15_min`, `button.bestnest_reset_away_alert` | "It's me" and the away reset |
| `binary_sensor.bestnest_package_at_the_door` | The package watch |

### Build your own cards

Everything the cards show is there for your own cards too.

| What | Where |
|---|---|
| The latest looks and events | `sensor.bestnest_timeline` attributes: `entries` (`t` time in epoch seconds, `s` camera, `n` name, `k` kinds, `zone`, `c` AI caption, `look`, and for a package nobody was seen bringing `after`: it came between `after` and `t`), `looks` (the street looks of the last 30 minutes), `last_person` (`{camera: {t, z, f}}`) |
| A quick look (a moving picture of a moment) | `/media/local/bestnest/.looks/<look>.webp` |
| The recordings | `media-source://media_source/local/bestnest/<YYYY-MM-DD>`: `<HHMMSS>.<camera>.<kinds>.<zones>.<late s>.<length s>.<m1\|m0>` + `.mp4` (the recording), `.nest.mp4` (Nest's own clip), `.jpg`, `.webp` (the moving thumbnail) |
| Where it moved | `<clip>.boxes.svg`: its `<desc>` is JSON, `{"v": 1, "b": [[seconds, x1, y1, x2, y2], ...]}`, the corners as fractions of the frame, 4 a second |
| A camera live, as the cards play it | `window.bestNestCameraConfig(camera, name)` gives a WebRTC Camera card config; set `el.__bestnest = true` on the `webrtc-camera` element for Best Nest Camera's behaviour (picture first, ● LIVE, pinch zoom) |
| When something new comes in | Events `bestnest_timeline_entry`, `bestnest_look_ready`, `bestnest_alerted`; `sensor.bestnest_last_event` changes with each clip; `bestnest_recording` when a recording starts |

Pictures and clips sit behind Home Assistant's login: sign a path first with the `auth/sign_path` websocket call.

```js
// A camera's newest moving picture, from your own card
const tl = hass.states["sensor.bestnest_timeline"].attributes;
const e = tl.entries.find((x) => x.s === "doorbell" && x.look);
const { path } = await hass.callWS({ type: "auth/sign_path", path: `/media/local/bestnest/.looks/${e.look}.webp`, expires: 3600 });
img.src = path;   // e.c is its AI caption
```

**Example: a live 3D floor plan.** One home built a three.js floor plan of the house from its robot vacuum's maps,
with everything on it built from the data above (the map card does the same on a flat picture):

- A bubble appears on the plan where a camera saw someone, playing that moment's moving picture (`looks` and `entries`),
  with the AI caption under it.
- While everyone's away, each camera's last person stays as a smaller, dimmed bubble with the time (`last_person`),
  until someone gets home.
- Tapping a bubble plays the whole recording with the yellow box following the person (the day's clips and their
  `.boxes.svg`).
- Tapping a camera on the plan opens it live, the same as the camera card (`bestNestCameraConfig`).

---

## App options

| Option | Default | What it does |
|---|---|---|
| `record` | `away` | `away`: only while nobody's home (`zone.home` is 0). `always`, or `never`. Per camera: the integration's options (below) |
| `keep_days` | 14 | Days of clips to keep (the oldest go first if the disk gets under 3 GB free) |
| `go2rtc` | `auto` | `auto`: use a go2rtc that's already running (the go2rtc app, Frigate's), else start Best Nest Camera's own. Or `built_in` / `external` |
| `go2rtc_config` | empty | Empty: Best Nest Camera writes go2rtc's config from your Google Nest integration. Or the path of your own config |
| `cameras` | empty | Only if a camera isn't matched by name: `{device: <Nest device name>, stream: <go2rtc stream>}` |
| `mask_cameras` | empty | Outdoor cameras whose always-moving spots (a tree in the wind) are learned and ignored |
| `door_triggers` | empty | Also record when a door opens or a lock unlocks: `{entity, stream, name, kind: open or unlock}` |
| `snapshots` | on | Save each camera's picture while someone watches it (posters) |
| `warm_doorbell` | on | Start a doorbell's stream when someone's at the door |

## Integration options

| Option | What it does |
|---|---|
| Title | The page's name in the sidebar and at the top of the page (default "Best Nest Camera") |
| AI task | For alert descriptions and timeline captions. The picture is sent to that AI provider |
| Alert views | How many recent alerts keep their live view and recording (default 10) |
| Record also while someone is home | Cameras whose events are recorded all the time, e.g. the outside ones. The others follow the app's `record` |
| Never record | Cameras whose events are never recorded (alerts and live view still work) |
| Camera tabs | The page's tabs (YAML), e.g. `- name: Outside` / `cameras: [front_yard, backyard]`. Empty: Cameras + Doorbell |

Recordings made while someone's home stay on the history page; the timeline only takes what happened while you were
away or asleep.

## The patched go2rtc

[go2rtc](https://github.com/AlexxIT/go2rtc) 1.10.0 by AlexxIT, built from its official source with the fixes in
[`best_nest/patches`](best_nest/patches) for Nest cameras:

- The MP4 start built from the video itself (Safari playback errors)
- Keyframe requests from Nest when the video starts, a packet is lost, or a viewer asks (a picture sooner)
- Sessions that are kept extended, and redialled when Google drops them
- Timeouts and retries for Google's API, and a guard against a crash when a viewer leaves

## Privacy

Clips, pictures and alerts are stored in Home Assistant's media folder (`media/bestnest`) and served behind its login.
Nothing is uploaded. The only exception is the optional AI: with an AI task chosen, the alert's picture (and, for
captions, the event's thumbnail) is sent to that provider.

## Credits

[go2rtc](https://github.com/AlexxIT/go2rtc) by Alexey Khit (MIT). Nest duplicate-receiver fix (now in go2rtc) by Roman Kamyk.

## Licence

MIT
