#!/bin/sh
# preview.sh <clip.mp4> <out.webp>
# The history's moving thumbnail, cropped to the activity like the Nest app's event list (whose thumbnails are ~80 pt
# squares looping ~1 s at ~10 fps): the stretch of the clip
# with the most movement (at most 4 s, sped up to fit) as a 1.5 s loop of 12 frames at 8 fps, cropped to a square
# that follows what moved and zooms with its size (at least a quarter of the picture's height), 192 px, animated WebP (~30-80 KB). An animated
# picture rather than a video: it plays on its own everywhere (iOS Low Power Mode stops autoplaying videos).
# Writes nothing and exits 1 when nothing moved (the card then shows the still). Prints, for the log:
#   window <start s> <length s> moved-in <samples with movement>/<samples> outer <px> zoom <per frame> bytes <n>
#   by <ffmpeg|pillow>
# A person event's preview follows person-shaped movement (see below), not the biggest (a passing car).
in=$1; out=$2; name=${3:-$(basename "$in")}   # <HHMMSS>.<stream>.<kinds>...: the recorder passes it (its file is temporary)
SIZE=192; FRAMES=12; FPS=8; MAXWIN=4; MINWIN=1.5
[ -s "$in" ] || exit 1
. "$(dirname "$0")/follow.sh"   # follow_path, follow_crop, motion_track, motion_objects, masks
MOTION_MASK=$(mask_for "$(echo "$name" | cut -d. -f2)")   # the camera's learned mask (e.g. a tree in the wind), if any
case ".$(echo "$name" | cut -d. -f3)," in *.person,*|*,person,*|*.ring,*|*,ring,*) person=1 ;; *) person=0 ;; esac
dims=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$in" 2>/dev/null)

# 1-2. Which stretch to show: where things moved, 4 times a second (follow.sh's motion_track +
# motion_objects; the first 1.5 s of Nest's start-up frames and specks don't count). A person / doorbell event takes the
# longest run of person-shaped movement (taller than wide, under a quarter of the picture; gaps up to 0.5 s; 2 samples
# at least): the biggest change can be a passing car. Otherwise, or with none, the longest run of any movement (3
# samples at least): shape can't tell a small, far person (flat boxes) from a car, so anything that moved still gets a
# moving picture. Nothing moved at all: exit 1 (no moving picture; the history marks the recording "gone before
# recording").
win=$(motion_track "$in" | motion_objects "${dims:-1280x720}" | awk -v dims="${dims:-1280x720}" -v person=$person \
        -v maxw=$MAXWIN -v minw=$MINWIN '
  function longest(A, need,   i, j, k, g, c, best) {
    best = 0
    for (i = 1; i <= n; i++) {
      if (!A[i]) continue
      j = i; g = 0; c = 1
      for (k = i + 1; k <= n; k++) { if (A[k]) { j = k; c++; g = 0 } else if (++g > 2) break }
      if (c > best) { best = c; LO = i; HI = j }
      i = j
    }
    return best >= need
  }
  BEGIN { split(dims, z, "x"); W = int(z[1] * 360 / z[2] / 2 + 0.5) * 2 }
  NF { n++; T[n] = $1
       M[n] = ($2 != "-" && $1 >= 1.5 && ($4 - $2 >= 4 || $5 - $3 >= 4))
       P[n] = M[n] && ($5 - $3) >= 0.8 * ($4 - $2) && ($4 - $2) * ($5 - $3) <= 0.25 * W * 360 }
  END {
    if (person && longest(P, 2)) kind = "person"
    else if (longest(M, 3)) kind = "any"
    else exit 1
    s = T[LO] - 0.25; e = T[HI]
    if (e - s > maxw) { m = (s + e) / 2; s = m - maxw / 2; e = m + maxw / 2 }
    if (e - s < minw) { m = (s + e) / 2; s = m - minw / 2; e = m + minw / 2 }
    if (s < 0) { e -= s; s = 0 }
    if (e > T[n]) { s -= e - T[n]; e = T[n]; if (s < 0) s = 0 }
    printf "%.2f %.2f %s", s, e - s, kind
  }') || exit 1
set -- $win; ss=$1; len=$2
[ "$3" = person ] && export FOLLOW_SHAPE=person   # the crop follows only person-shaped movement
rate=$(awk -v f=$FRAMES -v l="$len" 'BEGIN { printf "%.4f", f / l }')

# 2-3. A square of a fixed size that follows what moved over the stretch (follow.sh), at least a quarter of the height.
fp=$(follow_path "$in" "$ss" "$len" $FRAMES "$rate" 1 0.25)
S=${fp%% *}; seen=${fp##* }; set -- $fp; ZS=$5

# 4. The 12 frames, each shown 1/8 s. The second fps filter matters with ffmpeg 6.1: frames keep the first one's
# duration (1/rate) through setpts, and the constant-rate output then repeated the first frame (375 ms) and dropped two.
vf="fps=$rate,scale=-2:720,$(follow_crop "$fp" ${SIZE}x${SIZE} "$rate")"
tmp="$(dirname "$out")/.prev.$$.webp"
enc=ffmpeg
if ! nice -n 10 ffmpeg -hide_banner -loglevel error -y -ss "$ss" -t "$len" -i "$in" -an \
       -vf "$vf,settb=1/1000,setpts=N*1000/$FPS,fps=$FPS" -r $FPS -frames:v $FRAMES \
       -c:v libwebp_anim -lossless 0 -quality 60 -compression_level 4 -loop 0 -f webp "$tmp" 2>/dev/null || [ ! -s "$tmp" ]; then
  # No libwebp in this ffmpeg: the frames as JPEGs, put together by Pillow.
  rm -f "$tmp"; fr=$(mktemp -d /tmp/prev.XXXXXX); enc=pillow
  nice -n 10 ffmpeg -hide_banner -loglevel error -y -ss "$ss" -t "$len" -i "$in" -an -vf "$vf" -frames:v $FRAMES -q:v 3 "$fr/%02d.jpg" 2>/dev/null
  python3 - "$fr" "$tmp" "$FPS" <<'EOF' 2>/dev/null
import glob, sys
from PIL import Image
frames = [Image.open(f).convert("RGB") for f in sorted(glob.glob(sys.argv[1] + "/*.jpg"))]
if frames:
    frames[0].save(sys.argv[2], "WEBP", save_all=True, append_images=frames[1:], duration=round(1000 / int(sys.argv[3])),
                   loop=0, quality=60, method=4)
EOF
  rm -rf "$fr"
fi
[ -s "$tmp" ] || { rm -f "$tmp"; exit 1; }
mv "$tmp" "$out"
echo "window $ss $len moved-in $seen outer $S zoom $ZS bytes $(wc -c < "$out" | tr -d ' ') by $enc"
