#!/usr/bin/with-contenv sh
# (with-contenv: Home Assistant's base image keeps the add-on's environment, SUPERVISOR_TOKEN and TZ, for scripts that ask)
# Best Nest Camera: go2rtc (unless an existing one is used) and the recorder, each started again if it exits.
O=/data/options.json
opt() { jq -r "$1" "$O"; }
GO2RTC=$(opt '.go2rtc'); CONFIG=$(opt '.go2rtc_config // ""'); URL=$(opt '.go2rtc_url')
# auto: a go2rtc already answering at go2rtc_url (the go2rtc add-on, Frigate's...) is used as it is; else our own.
if [ "$GO2RTC" = auto ]; then
  if curl -s -m 3 -o /dev/null "${URL%/}/api"; then
    GO2RTC=external
    echo "go2rtc is already running at $URL: recording through it (Best Nest Camera's Nest fixes apply only to its own go2rtc)"
  else
    GO2RTC=built_in
  fi
fi
ROOT=/media/bestnest
mkdir -p "$ROOT"
# The CGI scripts and history.sh read the settings here (they don't inherit the add-on's environment).
umask 077
{
  echo "BN_ROOT=$ROOT"
  echo "BN_API=${URL%/}/api"
  echo "BN_MASK_CAMERAS=$(jq -r '.mask_cameras | join(",")' "$O")"
  echo "TZ=${TZ:-UTC}"
  echo "export BN_ROOT BN_API BN_MASK_CAMERAS TZ"
} > /tmp/bestnest.env
printf '%s' "$SUPERVISOR_TOKEN" > /tmp/supervisor_token
umask 022
# For the Best Nest Camera integration: how long clips are kept and when they're recorded (shown under the history list).
jq '{keep_days, record}' "$O" > "$ROOT/.settings.json"
umask 077
printf '%s' "$TZ" > /tmp/tz
umask 022
pids=""
trap 'kill $pids 2>/dev/null; exit 0' TERM INT
# Manual history modes (previews, masks), localhost only; in the foreground under this script (a busybox httpd that
# detaches itself didn't survive in Home Assistant's base image).
( while true; do httpd -f -p 127.0.0.1:1986 -h /www; echo "httpd exited ($?); again in 5 s"; sleep 5; done ) &
pids="$pids $!"
if [ "$GO2RTC" = built_in ]; then
  # Your own go2rtc config if go2rtc_config names one; else written from Home Assistant's Nest integration at each
  # start (nestconfig.py), so new cameras and a renewed Nest login are picked up.
  ( while true; do
      cfg="$CONFIG"
      if [ -z "$cfg" ]; then python3 /usr/local/bin/nestconfig.py /data/go2rtc.yaml && cfg=/data/go2rtc.yaml; fi
      if [ -n "$cfg" ] && [ -f "$cfg" ]; then /usr/local/bin/go2rtc -config "$cfg"; echo "go2rtc exited ($?); again in 3 s"; sleep 3
      else echo "no go2rtc config (set up Google Nest in Home Assistant, or set go2rtc_config); trying again in 60 s"; sleep 60; fi
    done ) &
  pids="$pids $!"
fi
# Posters: a frame of each camera someone is watching, about once a minute (never starts a stream by itself)
if [ "$(opt '.snapshots')" != false ]; then
  ( while true; do /usr/local/bin/capture.sh; echo "capture exited ($?); again in 10 s"; sleep 10; done ) &
  pids="$pids $!"
fi
( while true; do python3 /usr/local/bin/recorder.py; echo "recorder exited ($?); again in 5 s"; sleep 5; done ) &
pids="$pids $!"
wait
