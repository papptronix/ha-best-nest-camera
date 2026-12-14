#!/bin/sh
. /tmp/bestnest.env 2>/dev/null
. /usr/local/bin/alerts.sh
# warm.sh <stream> <seconds>: keeps <stream> running in go2rtc for <seconds>, with a consumer that throws the video
# away, so opening the camera (Cameras dashboard, a doorbell notification) shows live video at once instead of after
# the 3-5 s a Nest stream takes to start. Called again while it runs, it starts a new holder before stopping the old
# one (go2rtc stops a stream as soon as its last consumer leaves), so the stream stays up <seconds> from the latest
# call. Used by build/doorbell_warm.py: someone at the front door.
src=$1; secs=${2:-120}
case "$src" in ""|*[!a-z0-9_]*) exit 1 ;; esac
pidf=/tmp/warm_$src.pid
curl -sf -m $((secs + 30)) -o /dev/null "$API/stream.mp4?src=$src&duration=$secs" &
new=$!
old=$(cat "$pidf" 2>/dev/null)
echo "$new" > "$pidf"
if [ -n "$old" ]; then
  sleep 3  # the new holder is attached before the old one goes
  grep -q "src=$src&" "/proc/$old/cmdline" 2>/dev/null && kill "$old" 2>/dev/null
fi
wait "$new"
[ "$(cat "$pidf" 2>/dev/null)" = "$new" ] && rm -f "$pidf"
