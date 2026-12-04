#!/bin/sh
. /tmp/bestnest.env 2>/dev/null
. /usr/local/bin/alerts.sh
# alert_record.sh <stream> <name> <seconds> <slot> [<nest media path>]
# For an alert notification (cgi-bin/alert): saves a fresh frame as the slot's picture (the notification's thumbnail),
# and records <seconds> of the camera's MJPEG transcode (go2rtc <stream>_mjpeg) to $ALERTS/<name>_rec.mp4 (H.264), which
# cgi-bin/alertview plays once the alert is older than its live window. Recording the transcode, not the camera's H264:
# the doorbell's stream changes resolution a few seconds in (384x512 -> 960x1280), and replaying raw H264 across that
# came out grey, while the transcode (the same one the live view uses) handles it. The recorder is also what keeps the
# transcode running from the alert on, so pressing and holding the alert shows live video at once.
src=$1; name=$2; secs=${3:-20}; slot=$4; nest=$5
OUT=$ALERTS; SLOTS=$OUT/slots; mkdir -p "$SLOTS"
# Nest's own clip of the event: Nest's events reach HA seconds after they start, so by the time
# the recording below begins the person can be gone (a 22:42 doorbell alert: the AI described someone walking away, the
# recording showed an empty porch). The clip covers the event itself; alertview plays it first. It can take a little
# while to be ready (as event_still.sh): tried for up to a minute. Kept only while the slot is still this alert's.
if [ -n "$nest" ]; then
  (
    TOKEN=$(cat /tmp/supervisor_token 2>/dev/null)
    tmpc=$(mktemp /tmp/clip.XXXXXX)
    for i in 1 2 3 4 5 6; do
      code=$(curl -s -m 30 -o "$tmpc" -w "%{http_code}" -H "Authorization: Bearer $TOKEN" "http://supervisor/core$nest")
      [ "$code" = 200 ] && [ -s "$tmpc" ] && break
      [ "$code" = 404 ] && [ "$i" -ge 2 ] && break
      sleep 10
    done
    if [ "$code" = 200 ] && [ -s "$tmpc" ] && ffprobe -v error -select_streams v:0 -show_entries stream=codec_name -of csv=p=0 "$tmpc" >/dev/null 2>&1 \
       && grep -q " $name " "$SLOTS/$slot" 2>/dev/null; then
      mv "$tmpc" "$SLOTS/${slot}_clip.mp4"
    fi
    rm -f "$tmpc"
  ) &
fi
tmpv=$(mktemp /tmp/rec.XXXXXX)
timeout $((secs + 30)) ffmpeg -hide_banner -loglevel error -y -use_wallclock_as_timestamps 1 -f mpjpeg \
  -i "$API/stream.mjpeg?src=$(mjsrc "$src")" -t "$secs" -c copy -f matroska "$tmpv" &
rec=$!
tmpj=$(mktemp /tmp/still.XXXXXX)
if curl -sf -m 12 -o "$tmpj" "$API/frame.jpeg?src=$src" && [ -s "$tmpj" ]; then
  # Only if the slot still belongs to this alert (a newer alert may have taken it meanwhile).
  grep -q " $name " "$SLOTS/$slot" 2>/dev/null && mv "$tmpj" "$SLOTS/$slot.jpg"
fi
rm -f "$tmpj"
# A sharper still: a cold Nest stream starts at 640x360 (doorbell 384x512), so the thumbnail and
# the AI's picture 1 were almost always that small startup frame. If so, try again ~6 s and ~10 s after the alert (Nest
# steps up 3-8 s in) and keep a larger real frame. Then tell HA the still is final (sensor.alert_still_ready = slot;
# security.py's AI description waits for it, at most 11 s).
SHARP=900000  # pixels: 1920x1080, 960x1280 and the kitchen's 1152x864 are above; startup sizes are ~0.2 M
(
  . /usr/local/bin/frames.sh  # looks_real
  px() { ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$1" 2>/dev/null | awk -Fx '{ print ($1 * $2) + 0 }'; }
  t0=$(cut -d" " -f3 "$SLOTS/$slot" 2>/dev/null); t0=${t0:-$(date +%s)}
  have=$(px "$SLOTS/$slot.jpg"); have=${have:-0}
  for at in 6 10; do
    [ "$have" -ge "$SHARP" ] && break
    wait_s=$((t0 + at - $(date +%s))); [ "$wait_s" -gt 0 ] && sleep "$wait_s"
    tmps=$(mktemp /tmp/still2.XXXXXX)
    if curl -sf -m 4 -o "$tmps" "$API/frame.jpeg?src=$src" && [ -s "$tmps" ] && looks_real "$tmps"; then
      got=$(px "$tmps"); got=${got:-0}
      if [ "$got" -gt "$have" ] && grep -q " $name " "$SLOTS/$slot" 2>/dev/null; then mv "$tmps" "$SLOTS/$slot.jpg"; have=$got; fi
    fi
    rm -f "$tmps"
  done
  TOKEN=$(cat /tmp/supervisor_token 2>/dev/null)
  [ -n "$TOKEN" ] && grep -q " $name " "$SLOTS/$slot" 2>/dev/null && curl -sf -m 10 -o /dev/null -X POST \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d "{\"slot\": \"$slot\", \"stage\": \"still\", \"pixels\": $have}" \
    http://supervisor/core/api/events/bestnest_alert
) &
# Kept as H.264: the MJPEG copy was 4-17 MB per 20 s and the recordings were a quarter of every
# nightly backup; H.264 at the transcode's size is under 1 MB. The transcode's size doesn't change mid-stream (it scales
# to 540 high and Nest keeps the aspect ratio when it steps up). If the encode fails, the MJPEG copy is kept as before.
if wait "$rec" && [ -s "$tmpv" ]; then
  tmpm=$(mktemp /tmp/recmp4.XXXXXX)
  if nice -n 10 ffmpeg -hide_banner -loglevel error -y -i "$tmpv" -an \
       -vf "fps=10,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p" -c:v libx264 -preset veryfast -crf 24 -g 20 \
       -movflags +faststart -f mp4 "$tmpm" && [ -s "$tmpm" ]; then
    # A yellow box around what moved, following it (motion_box.sh), drawn before the recording is saved, so the alert's
    # replay always has it; ~2-4 s.
    # Nothing moved, or it fails: the recording as it is.
    tmpb=$(mktemp /tmp/recbox.XXXXXX); tmpk=$(mktemp /tmp/recpeak.XXXXXX)
    PEAK_JPG="$tmpk" /usr/local/bin/motion_box.sh "$tmpm" "$tmpb" "$src" >/dev/null 2>&1 && [ -s "$tmpb" ] && mv "$tmpb" "$tmpm"
    rm -f "$tmpb"
    mv "$tmpm" "$OUT/${name}_rec.mp4"
    # The moment the box was largest (with the box), for HA's second look when the first still missed the subject
    #: slots/<NN>_motion.jpg,
    # then sensor.alert_motion_ready = slot (moved: false when nothing moved).
    moved=false
    if [ -s "$tmpk" ] && grep -q " $name " "$SLOTS/$slot" 2>/dev/null; then mv "$tmpk" "$SLOTS/${slot}_motion.jpg"; moved=true; fi
    rm -f "$tmpk"
    TOKEN=$(cat /tmp/supervisor_token 2>/dev/null)
    [ -n "$TOKEN" ] && grep -q " $name " "$SLOTS/$slot" 2>/dev/null && curl -sf -m 10 -o /dev/null -X POST \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d "{\"slot\": \"$slot\", \"stage\": \"motion\", \"moved\": $moved}" \
      http://supervisor/core/api/events/bestnest_alert
  else
    mv "$tmpv" "$OUT/${name}_rec.mkv"
  fi
  rm -f "$tmpm"
fi
rm -f "$tmpv"
# Recordings are only reachable through a slot, and the 30 slots go round in a day or two.
find "$OUT" -maxdepth 1 \( -name '*_rec.mkv' -o -name '*_rec.mp4' \) -mmin +4320 -delete 2>/dev/null
