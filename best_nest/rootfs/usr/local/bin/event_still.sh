#!/bin/sh
. /tmp/bestnest.env 2>/dev/null
. /usr/local/bin/alerts.sh
# event_still.sh <stream> <nest media path> <event time, epoch seconds>
# A camera's Cameras dashboard poster ($SNAPSHOTS/<stream>.jpg, as capture.sh saves) from Nest's own media
# of a camera event: the middle frame of its clip preview, taken when it happened, without opening the stream. Only the
# doorbell keeps event media (the other Nest cams have none); build/camera_snapshots.py calls this on each doorbell
# event, so the poster shows the last thing at the door rather than the last time someone watched it.
# Kept only if it's newer than the poster already there (someone may be watching live, and Nest's events reach HA
# 30-60 s late). The media can take a little while to be ready: tried for up to a minute (as footage.sh).
. /usr/local/bin/frames.sh  # looks_real
src=$1; nest=$2; t=$3
case "$src" in ""|*[!a-z0-9_]*) exit 1 ;; esac
case "$nest" in /api/nest/event_media/*) ;; *) exit 1 ;; esac
case "$t" in ""|*[!0-9]*) t=$(date +%s) ;; esac
DIR=$SNAPSHOTS; mkdir -p "$DIR"
TOKEN=$(cat /tmp/supervisor_token 2>/dev/null)
# One at a time per camera: motion, person and chime of the same visit arrive together.
lock=/tmp/event_still_$src.lock
mkdir "$lock" 2>/dev/null || exit 0
tmp=$(mktemp -d /tmp/still.XXXXXX)
trap 'rm -rf "$tmp" "$lock"' EXIT

for i in 1 2 3 4 5 6; do
  code=$(curl -s -m 30 -o "$tmp/nest.bin" -w "%{http_code}" -H "Authorization: Bearer $TOKEN" "http://supervisor/core$nest")
  [ "$code" = 200 ] && [ -s "$tmp/nest.bin" ] && break
  [ "$code" = 404 ] && [ "$i" -ge 2 ] && exit 0
  sleep 10
done
[ "$code" = 200 ] && [ -s "$tmp/nest.bin" ] || exit 0

# The middle frame (the doorbell's preview: 1 s, 10 frames, 640x854 portrait like its live view).
n=$(ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames -of csv=p=0 "$tmp/nest.bin" 2>/dev/null)
case "$n" in ""|*[!0-9]*) n=1 ;; esac
ffmpeg -hide_banner -loglevel error -y -i "$tmp/nest.bin" -vf "select=eq(n\,$((n / 2)))" -frames:v 1 -q:v 3 "$tmp/still.jpg" \
  && [ -s "$tmp/still.jpg" ] && looks_real "$tmp/still.jpg" || exit 0

# Not over a newer picture (capture.sh's frames of a live view carry the time they were taken).
[ -e "$DIR/$src.jpg" ] && [ "$(stat -c %Y "$DIR/$src.jpg")" -ge "$t" ] && exit 0
cp "$tmp/still.jpg" "$DIR/.$src.event.tmp" && mv "$DIR/.$src.event.tmp" "$DIR/$src.jpg" || exit 0
touch -d "@$t" "$DIR/$src.jpg" 2>/dev/null
# The "Snapshot · 9:41 PM" label: when it happened.
curl -sf -m 10 -o /dev/null -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d "{\"stream\": \"$src\", \"t\": $t, \"source\": \"event\"}" \
  http://supervisor/core/api/events/bestnest_snapshot
