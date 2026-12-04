#!/bin/sh
# boxes.sh <video> <out.svg> [<name: HHMMSS.stream...>]
# Where things moved in a history clip, for the yellow box the history card draws over the playing video, so the motion
# is easy to spot. The box isn't burned into the clip: the card draws it, crisp at any size and moving smoothly
# between the samples.
# 4 times a second, where the moving thing was (follow.sh's motion_track + motion_objects: grey, slight blur, a pixel
# counts when it changed by more than 20 levels, a row or column when ~1% of it changed; the overlap of consecutive
# change regions; a region over half the picture doesn't count), as fractions of the picture.
# An SVG because HA's media server only serves pictures, video and sound (a .json gets 404); the data is in <desc>:
#   {"v":1,"b":[[<t s>,<x1>,<y1>,<x2>,<y2>],...]}   (only moments where something moved)
# Writes nothing and exits 1 when nothing moved. Prints "boxes <n>".
in=$1; out=$2
[ -s "$in" ] || exit 1
. "$(dirname "$0")/follow.sh"   # motion_track, motion_objects, masks
MOTION_MASK=$(mask_for "$(echo "${3:-$(basename "$in")}" | cut -d. -f2)")   # its camera's learned mask (the recorder passes the name: its file is temporary)
dims=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$in" 2>/dev/null)
[ -n "$dims" ] || exit 1
list=$(motion_track "$in" | motion_objects "$dims" | awk -v dims="$dims" '
  BEGIN { split(dims, z, "x"); W3 = int(z[1] * 360 / z[2] / 2 + 0.5) * 2 }
  NF && $2 != "-" { if ($4 - $2 < 4 && $5 - $3 < 4) next   # specks
                    printf "%s[%.2f,%.4f,%.4f,%.4f,%.4f]", (k++ ? "," : ""), $1, $2 / W3, $3 / 360, $4 / W3, $5 / 360 }')
[ -n "$list" ] || exit 1
tmp="$(dirname "$out")/.boxes.$$.svg"
printf '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %s %s"><desc>{"v":1,"b":[%s]}</desc></svg>\n' \
  "${dims%x*}" "${dims#*x}" "$list" > "$tmp" && mv "$tmp" "$out" || { rm -f "$tmp"; exit 1; }
echo "boxes $(echo "$list" | tr -cd '[' | wc -c | tr -d ' ')"
