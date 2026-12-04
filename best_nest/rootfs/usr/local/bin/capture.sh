#!/bin/sh
. /tmp/bestnest.env 2>/dev/null
. /usr/local/bin/alerts.sh
# Saves a frame of every camera someone is watching to $SNAPSHOTS/<stream>.jpg: when a stream goes live
# (after one 2 s check, so Nest's garbled first frames are skipped; only if the poster is over 6 h old), ~10 s in, then
# every EVERY seconds while it's watched; a smaller frame never replaces a recent sharper poster. Only streams that are already running are captured (our own
# curl requests don't count as viewers), so this never starts or prolongs a Nest stream by itself.
# HA shows these through local_file cameras (camera.<stream>_snapshot) as the Cameras dashboard posters.
DIR=$SNAPSHOTS
STATE=/tmp/snapshots
# 60 s: each frame.jpeg joins the running stream as a new consumer, and go2rtc asks Nest
# for 2 keyframes for every joiner. Every 10 s that added ~10 forced keyframes a minute per watched camera; by day each
# one comes with a 0.5-0.8 s pause for every viewer. Posters are at most a minute old instead.
EVERY=60
mkdir -p "$DIR" "$STATE"
rm -f "$STATE"/*

. /usr/local/bin/frames.sh  # looks_real

# Pixels of a JPEG (0 if unreadable).
pixels() {
  ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$1" 2>/dev/null \
    | awk -Fx '{ print ($1 * $2) + 0 }'
}

# A poster younger than this is never replaced by a smaller frame: Nest streams start at 640x360 (doorbell
# 384x512) and step up to 1920x1080 (960x1280) 3-30 s in, so a short look used to leave a blurry poster (5 of 10 on
# 2026-11-24). By pixels, not width: the doorbell is portrait.
KEEP_SHARP=21600

poster_fresh() {  # poster_fresh <stream>: a poster younger than KEEP_SHARP exists
  [ -s "$DIR/$1.jpg" ] && [ $(( $(date +%s) - $(stat -c %Y "$DIR/$1.jpg" 2>/dev/null || echo 0) )) -lt $KEEP_SHARP ]
}

capture() {
  s=$1
  if curl -sf -m 20 -o "$DIR/.$s.tmp" "$API/frame.jpeg?src=$s" && [ -s "$DIR/.$s.tmp" ] && looks_real "$DIR/.$s.tmp"; then
    if poster_fresh "$s" && [ "$(pixels "$DIR/.$s.tmp")" -lt "$(pixels "$DIR/$s.jpg")" ]; then
      rm -f "$DIR/.$s.tmp" "$STATE/$s.busy"; return  # keep the sharper poster
    fi
    mv "$DIR/.$s.tmp" "$DIR/$s.jpg"
    # When it was taken, for the "Snapshot · 9:41 PM" label on the Cameras dashboard (input_datetime.<stream>_snapshot_time).
    [ -n "$SUPERVISOR_TOKEN" ] && curl -sf -m 10 -o /dev/null -X POST \
      -H "Authorization: Bearer $SUPERVISOR_TOKEN" -H "Content-Type: application/json" \
      -d "{\"stream\": \"$s\", \"t\": $(date +%s)}" \
      http://supervisor/core/api/events/bestnest_snapshot
  else
    rm -f "$DIR/.$s.tmp"
  fi
  rm -f "$STATE/$s.busy"
}

sleep 5
prev=""
while true; do
  now=$(date +%s)
  active=$(curl -sf -m 5 "$API/streams" | jq -r 'to_entries[]
      | select([.value.consumers[]? | select((.user_agent // "") | test("curl") | not)] | length > 0)
      | select(any(.value.producers[]?; .receivers != null)) | .key')
  for s in $active; do
    # <stream>_mjpeg are the alert-only transcodes (alertview, alert_record.sh): no dashboard poster or helper of their own.
    case "$s" in *_mjpeg) continue ;; esac
    [ -e "$STATE/$s.busy" ] && continue
    # Skip the first check after a stream comes up: Nest's first frames can be garbled while it switches resolution.
    echo "$prev" | grep -qx "$s" || continue
    [ -e "$STATE/$s.up" ] || echo "$now" > "$STATE/$s.up"
    up=$(cat "$STATE/$s.up"); last=$(cat "$STATE/$s.last" 2>/dev/null || echo 0)
    # Captures in a viewing session: one at once only if there's no recent poster (that frame is usually the small
    # startup one), one ~10 s in (after the step-up to full size), then every EVERY seconds.
    due=no
    if [ "$last" = 0 ] && ! poster_fresh "$s"; then due=yes
    elif [ "$now" -ge $((up + 10)) ] && [ "$last" -lt $((up + 10)) ]; then due=yes
    elif [ "$last" != 0 ] && [ $((now - last)) -ge $EVERY ]; then due=yes
    fi
    if [ "$due" = yes ]; then
      touch "$STATE/$s.busy"
      echo "$now" > "$STATE/$s.last"
      capture "$s" &
    fi
  done
  # Streams that stopped start a new session next time they come up.
  for f in "$STATE"/*.up; do [ -e "$f" ] || continue; n=$(basename "$f" .up); echo "$active" | grep -qx "$n" || rm -f "$f" "$STATE/$n.last"; done
  prev=$active
  # Alert recordings, thumbnails, slots and request files (script.security_alert_media) are kept for 3 days (user
  # request 2026-11-05); a slot goes with its picture, so an old notification shows black rather than opening the camera.
  if [ $((now % 1800)) -lt 2 ]; then find "$ALERTS" -type f -mmin +4320 -delete 2>/dev/null; find "$ALERTS" -mindepth 1 -type d -empty -mmin +60 -delete 2>/dev/null; find "$LOOKS" -type f -mtime +14 ! -name "placeholder*" -delete 2>/dev/null; fi
  sleep 2
done
