#!/bin/sh
. /tmp/bestnest.env 2>/dev/null
. /usr/local/bin/alerts.sh
# motion_box.sh <in.mp4> <out.mp4> [<stream>]
# The alert recording with a yellow box around what moved. alert_record.sh runs it on each recording before saving it,
# so the replay ("Recorded · <time>", cgi-bin/alertview) shows it; Nest's clip and snapshot before it stay as they are.
# The box follows what moved and matches its size: 4 times a second, where the moving thing was (follow.sh's
# motion_track + motion_objects: grey, slight blur, a pixel counts when it changed by more than 20 levels, a row or
# column when ~1% of it changed; the overlap of consecutive change regions), each side padded by 8% of itself + 3 px,
# moving smoothly between those moments frame by frame (one drawbox per frame; follow.sh's box_filters, shared with
# every yellow box). It stays up for up to half a second while the movement pauses. A moment where over half the
# picture changed (a resolution step, night vision switching) gets no box.
# Writes nothing and exits 1 when nothing moved (the recording is kept as it was). Prints "boxes <n>".
# PEAK_JPG=<file>: also saves the boxed recording's frame where the box is largest there (a JPEG), for the
# alert's AI second look (build/security.py: the first still can miss a person who crosses the picture later).
in=$1; out=$2
[ -s "$in" ] || exit 1
. "$(dirname "$0")/follow.sh"   # box_filters, masks
MOTION_MASK=$(mask_for "$3")   # the camera's learned mask (a tree in the wind), if any
boxes=$(box_filters "$in")
[ -n "$boxes" ] || exit 1
tmp="$(dirname "$out")/.box.$$.mp4"
if nice -n 10 ffmpeg -hide_banner -loglevel error -y -i "$in" -an -vf "$boxes,format=yuv420p" \
     -c:v libx264 -preset veryfast -crf 24 -g 20 -movflags +faststart -f mp4 "$tmp" 2>/dev/null && [ -s "$tmp" ]; then
  mv "$tmp" "$out"
  if [ -n "$PEAK_JPG" ]; then
    # each box: "w=<w>:h=<h>:color=..:t=..:enable='gte(t,<start>" -> the start of the largest one (+ a frame)
    peak=$(echo "$boxes" | grep -o "w=[0-9]*:h=[0-9]*:color=[^:]*:t=[0-9]*:enable='gte(t,[0-9.]*" \
      | awk -F'[=:,]' '{ a = $2 * $4; if (a > best) { best = a; at = $NF + 0 } } END { if (at != "") printf "%.2f", at + 0.05 }')
    [ -n "$peak" ] && ffmpeg -hide_banner -loglevel error -y -ss "$peak" -i "$out" -frames:v 1 -q:v 3 -f mjpeg "$PEAK_JPG" 2>/dev/null
  fi
  echo "boxes $(echo "$boxes" | grep -o 'drawbox=' | wc -l | tr -d ' ')"
  exit 0
fi
rm -f "$tmp"
exit 1
