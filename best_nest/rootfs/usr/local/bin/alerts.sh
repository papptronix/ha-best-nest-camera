# Sourced by the alert, snapshot and quick-look scripts: where alerts live, go2rtc's API, and the MJPEG source for a camera's live view.
ALERTS=${BN_ROOT:-/media/bestnest}/.alerts
API=${BN_API:-http://127.0.0.1:1984/api}
SNAPSHOTS=${BN_ROOT:-/media/bestnest}/.snapshots   # each camera's latest frame (dashboard posters)
LOOKS=${BN_ROOT:-/media/bestnest}/.looks           # quick looks (short moving pictures of a moment)
mkdir -p "$ALERTS/slots" "$SNAPSHOTS" "$LOOKS" 2>/dev/null
# The alert views play MJPEG: the camera's tuned <stream>_mjpeg transcode when go2rtc has one (Best Nest Camera's own config
# does), else the camera itself (go2rtc transcodes it to MJPEG on demand).
mjsrc() {
  if curl -sf -m 3 "$API/streams" 2>/dev/null | jq -e --arg s "${1}_mjpeg" 'has($s)' >/dev/null 2>&1; then echo "${1}_mjpeg"; else echo "$1"; fi
}
