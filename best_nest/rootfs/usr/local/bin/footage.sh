#!/bin/sh
. /tmp/bestnest.env 2>/dev/null
. /usr/local/bin/alerts.sh
# footage.sh <stream> <name> <seconds> [<nest media path> [motion_only [follow]]]
# A quick look for the Home tab timeline (activity_timeline.py), saved as /media/timeline/<name>.webp (animated WebP;
# GIF if this ffmpeg has no WebP encoder) and shown behind HA login through the quick-look camera pool. Fires the Home
# Assistant event timeline_clip_ready {name, file, stream, ok}. capture.sh deletes them after 14 days.
#
# With a Nest media path (a camera event's attachment, e.g. /api/nest/event_media/<device>/<event>/thumbnail): Nest's
# own picture of the event, taken when it happened. The doorbell's is an animated preview of the person at the door,
# kept in its portrait shape; Nest's events reach HA 30-60 s late, so a fresh recording often showed an empty porch
# . The media can take a little while to be ready: tried for up to a minute. If there's none (most Nest
# cams have no event images), it falls back to a recording.
# Otherwise (or as the fallback): records <seconds> of the camera (go2rtc). With "follow" (the Home timeline's own
# looks, which the Home plan's person bubbles show too): zoomed in on what moved and following it (follow.sh; 16:9, the doorbell 3:4, at least half the
# picture's height so it stays sharp), the whole picture if nothing moved. Without it (the AI's looks,
# script.ai_camera_look: the porch or garage needs the whole scene): the whole picture with a yellow box that follows
# whatever moved and matches its size. With "motion_only", the recording is only kept if something moved (the second quick look of a camera
# event). Test: a name starting "test_" fires no event (the quick-look pool would show it); a saved clip
# $ALERTS/sim/<stream>.mp4 stands in for the camera.
src=$1; name=$2; secs=${3:-3}; nest=${4:-}; mode=${5:-}; crop=${6:-}
. /usr/local/bin/follow.sh   # follow_path, follow_crop, box_filters, masks
MOTION_MASK=$(mask_for "$src")   # the camera's learned mask (a tree in the wind), if any
OUT=$LOOKS; mkdir -p "$OUT"
tmp=$(mktemp -d /tmp/footage.XXXXXX)
ok=false; file=""
TOKEN=$(cat /tmp/supervisor_token 2>/dev/null)

webp() {  # webp <input> <video filter>: animated WebP (or GIF) into $OUT/$name
  if ffmpeg -hide_banner -loglevel error -y -i "$1" -vf "$2" -an -c:v libwebp_anim -loop 0 -quality 60 \
       -compression_level 4 "$tmp/out.webp" 2>/dev/null && [ -s "$tmp/out.webp" ]; then
    file=$name.webp; mv "$tmp/out.webp" "$OUT/$file" && ok=true
  elif ffmpeg -hide_banner -loglevel error -y -i "$1" \
       -vf "$2,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse=dither=bayer" -loop 0 "$tmp/out.gif" \
       && [ -s "$tmp/out.gif" ]; then
    file=$name.gif; mv "$tmp/out.gif" "$OUT/$file" && ok=true
  fi
}

# 1. Nest's own media for the event.
if [ -n "$nest" ] && [ "$nest" != "-" ]; then
  for i in 1 2 3 4 5 6; do
    code=$(curl -s -m 30 -o "$tmp/nest.bin" -w "%{http_code}" -H "Authorization: Bearer $TOKEN" "http://supervisor/core$nest")
    [ "$code" = 200 ] && [ -s "$tmp/nest.bin" ] && break
    [ "$code" = 404 ] && [ "$i" -ge 2 ] && break   # this camera keeps no event media
    sleep 10
  done
  if [ "$code" = 200 ] && [ -s "$tmp/nest.bin" ]; then
    # Portrait (the doorbell) stays portrait at 480 high; landscape fits 640x360 like the recordings.
    webp "$tmp/nest.bin" "fps=8,scale='if(gt(ih,iw),-2,640)':'if(gt(ih,iw),480,-2)',scale=trunc(iw/2)*2:trunc(ih/2)*2"
  fi
fi

# 2. A recording (the fallback, or the extra quick look): following what moved, or with the yellow motion box.
if [ "$ok" != true ]; then
  if [ -f "$ALERTS/sim/$src.mp4" ]; then cp "$ALERTS/sim/$src.mp4" "$tmp/raw.mp4"; got=yes   # test mode
  elif curl -sf -m $((secs + 40)) -o "$tmp/raw.mp4" "$API/stream.mp4?src=$src&duration=$secs"; then got=yes
  else got=no; fi
  wh=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$tmp/raw.mp4" 2>/dev/null)
  portrait=no; [ -n "$wh" ] && [ "${wh#*,}" -gt "${wh%,*}" ] && portrait=yes
  if [ "$got" = yes ] && [ -s "$tmp/raw.mp4" ] && [ "$crop" = follow ]; then
    d=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$tmp/raw.mp4" 2>/dev/null)
    n=$(awk -v d="${d:-3}" 'BEGIN { printf "%d", d * 8 + 2 }')
    if [ "$portrait" = yes ]; then aspect=0.75; size=360x480; else aspect=1.7778; size=640x360; fi
    fp=$(follow_path "$tmp/raw.mp4" 0 "${d:-3}" "$n" 8 "$aspect" 0.5)
    seen=${fp##* }; good=${seen%/*}
    if [ "$mode" = motion_only ] && [ "${good:-0}" -lt 1 ]; then
      :   # nothing moved: no extra quick look
    elif [ "${good:-0}" -ge 2 ]; then
      webp "$tmp/raw.mp4" "fps=8,scale=-2:720,$(follow_crop "$fp" "$size" 8)"
    elif [ "$portrait" = yes ]; then
      webp "$tmp/raw.mp4" "scale=-2:480,fps=8"
    else
      webp "$tmp/raw.mp4" "fps=8,scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2:color=black"
    fi
  elif [ "$got" = yes ] && [ -s "$tmp/raw.mp4" ]; then
    # A yellow box that follows what moved and matches its size, frame by frame (follow.sh's box_filters;
    # was one fixed box around everything that moved), drawn at 360 high.
    w360=$(echo "$wh" | awk -F, '{ if ($2 > 0) print int($1 * 360 / $2 / 2 + 0.5) * 2; else print 640 }')
    boxes=$(box_filters "$tmp/raw.mp4" "${w360}x360")
    draw=""; [ -n "$boxes" ] && draw=",$boxes"
    # The extra quick look of a camera event: only worth showing if it caught something moving.
    if [ "$mode" = motion_only ] && [ -z "$draw" ]; then
      :
    else
      # Landscape cameras: 640x360 like the rest. Portrait (the doorbell): portrait, 480 high, no black bars.
      if [ "$portrait" = yes ]; then
        webp "$tmp/raw.mp4" "scale=-2:360$draw,scale=-2:480,fps=8"
      else
        webp "$tmp/raw.mp4" "scale=-2:360$draw,fps=8,scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2:color=black"
      fi
    fi
  fi
fi
rm -rf "$tmp"
case "$name" in test_*) exit 0 ;; esac
curl -sf -m 10 -o /dev/null -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d "{\"name\": \"$name\", \"file\": \"$file\", \"stream\": \"$src\", \"ok\": $ok}" http://supervisor/core/api/events/bestnest_look_ready
