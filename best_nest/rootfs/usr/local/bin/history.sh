#!/bin/sh
# history.sh <stream> <event epoch> <kind> <zone slug> <event id> <nest media path|-> <mode> <keep days>
# Best Nest Camera's recorder (recorder.py) runs this for each Nest camera event it should record: a clip of the event, kept
# <keep days> days. Nothing streams in between events: an event starts a recording of its camera (go2rtc), which runs
# until 12 s after that camera's last event (20 s at least, 90 s at most). Events that arrive meanwhile join it, like one
# Nest event session. The recording can only start once the event reaches Home Assistant (Nest events arrive ~3 s after
# Nest saw something, and a stream takes 2-4 s to give a picture), so the file name keeps how late it began.
#
# Files, in $BN_ROOT/<YYYY-MM-DD>/ (default /media/bestnest; Home Assistant serves /media behind its login as the
# media source "local"):
#   <HHMMSS>.<stream>.<kinds>.<zones>.<late s>.<length s>.<m1|m0>.jpg   thumbnail (always; every event shows)
#   ... .mp4        the recording (720 high, H.264, with the camera's sound as AAC), missing if the camera didn't stream
#   ... .nest.mp4   Nest's own clip of the moment (only cameras whose events carry a video: Nest doorbells)
#   ... .webp       the moving thumbnail (preview.sh): the moment with the most movement as a 1.5 s loop, cropped to a
#                   square that follows it; from Nest's clip when there is one; none when nothing moved
#   ... .boxes.svg  where things moved in the .mp4, 4 times a second (boxes.sh): the card's yellow box over the playing
#   ... .nest.boxes.svg  video (and over Nest's clip); none when nothing moved
# kinds/zones: comma-separated (person, motion, sound, ring, test / Nest zone name, '-' = none); m1 = something moved in
# the recording. Fires bestnest_update {stream, day, file} for each new file, and before it, as soon as a recording starts
# (and for each event that joins it), bestnest_recording {stream, day, time, kind, zone}: <day> and <time> (HHMMSS) are the
# ones its files will have, so the list can show it while it is still being recorded.
# Mode "nest": only Nest's clip, for an event whose recording is already running (a second notice of the same event that
# now carries Nest's video). Mode "previews" / "repreviews": make the moving thumbnails missing from the saved clips
# (repreviews: all of them again), one after another, logged in $ROOT/.previews.log; the other arguments are ignored.
s=$1; t=$2; k=$3; z=${4:--}; id=$5; nest=${6:--}; mode=$7; keep=${8:-14}; days=$9
. /tmp/bestnest.env 2>/dev/null  # run.sh writes the settings here (CGI scripts don't inherit the environment)
ROOT=${BN_ROOT:-/media/bestnest}
RUN=/tmp/history
API=${BN_API:-http://127.0.0.1:1984/api}
MIN=20; TAIL=12; MAX=90   # seconds: shortest clip, kept after the camera's last event, longest clip
FREE_KB=3000000          # always leave 3 GB free on the disk (oldest days go first)
export TZ="$(cat /tmp/tz 2>/dev/null)"   # CGI scripts don't inherit the add-on's environment (run.sh)
TOKEN=$(cat /tmp/supervisor_token 2>/dev/null)
mkdir -p "$ROOT" "$RUN/ids"
. /usr/local/bin/frames.sh  # looks_real
. /usr/local/bin/follow.sh  # motion_graph, masks (a camera's tree in the wind doesn't count as movement)
now=$(date +%s)
case "$t" in ''|*[!0-9]*) t=$now ;; esac
[ "$t" -gt "$now" ] && t=$now
[ "$t" -lt $((now - 86400)) ] && t=$now

fire() {  # fire <day> <file>
  [ -n "$TOKEN" ] && curl -sf -m 10 -o /dev/null -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d "{\"stream\": \"$s\", \"day\": \"$1\", \"file\": \"$2\"}" http://supervisor/core/api/events/bestnest_update
}

started() {  # started <event epoch the recording is named after>: this event is being recorded (in the background: nothing waits for it)
  [ -n "$TOKEN" ] && curl -sf -m 10 -o /dev/null -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
    -d "{\"stream\": \"$s\", \"day\": \"$(date -d "@$1" +%F)\", \"time\": \"$(date -d "@$1" +%H%M%S)\", \"kind\": \"$k\", \"zone\": \"$z\"}" \
    http://supervisor/core/api/events/bestnest_recording &
}

thumb() {  # thumb <video> <seconds in> <out.jpg>: one frame, 240 high
  ffmpeg -hide_banner -loglevel error -y -ss "$2" -i "$1" -frames:v 1 -vf "scale=-2:240" -q:v 5 "$3" 2>/dev/null && [ -s "$3" ]
}

# Nest's own clip of event $id (the doorbell's covers the moment itself), added next to that event's recording once it
# is saved. The media can take up to a minute to be ready (as alert_record.sh).
nest_clip() {
  tmpn=$(mktemp /tmp/histnest.XXXXXX)
  code=000
  for i in 1 2 3 4 5 6; do
    code=$(curl -s -m 30 -o "$tmpn" -w "%{http_code}" -H "Authorization: Bearer $TOKEN" "http://supervisor/core$nest")
    [ "$code" = 200 ] && [ -s "$tmpn" ] && break
    [ "$code" = 404 ] && [ "$i" -ge 2 ] && break
    sleep 10
  done
  if [ "$code" != 200 ] || [ ! -s "$tmpn" ]; then rm -f "$tmpn"; return; fi
  for i in $(seq 1 100); do [ -s "$RUN/ids/$id.base" ] && break; sleep 2; done
  base=$(cat "$RUN/ids/$id.base" 2>/dev/null)
  [ -n "$base" ] && [ -e "$base.jpg" ] || { rm -f "$tmpn"; return; }
  d=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$tmpn" 2>/dev/null)
  f=$(awk -v d="$d" 'BEGIN { if (d > 0 && d < 4) printf "%.3f", 4 / d; else print 1 }')   # a short preview lasts 4 s
  dir=${base%/*}; tmpo="$dir/.nest.$$.mp4"; tmpj="$dir/.nest.$$.jpg"; tmpw="$dir/.nest.$$.webp"
  if nice -n 10 ffmpeg -hide_banner -loglevel error -y -i "$tmpn" -an \
       -vf "setpts=$f*PTS,fps=10,scale=-2:720,format=yuv420p" -c:v libx264 -preset veryfast -crf 26 -movflags +faststart \
       -f mp4 "$tmpo" 2>/dev/null && [ -s "$tmpo" ]; then
    mv "$tmpo" "$base.nest.mp4"
    # Nest's picture of the moment shows who it was: the better thumbnail, and the moving one.
    thumb "$base.nest.mp4" 2 "$tmpj" && looks_real "$tmpj" && mv "$tmpj" "$base.jpg"
    /usr/local/bin/preview.sh "$base.nest.mp4" "$tmpw" >/dev/null 2>&1 && mv "$tmpw" "$base.webp"
    /usr/local/bin/boxes.sh "$base.nest.mp4" "$base.nest.boxes.svg" >/dev/null 2>&1
    fire "${dir##*/}" "${base##*/}.nest.mp4"
  fi
  rm -f "$tmpn" "$tmpo" "$tmpj" "$tmpw"
}

prune() {  # at most once an hour: days older than <keep>, then the oldest days while the disk is short (never today)
  st="$RUN/pruned"
  [ -e "$st" ] && [ $(( $(date +%s) - $(stat -c %Y "$st") )) -lt 3600 ] && return
  touch "$st"
  cutoff=$(date -d "@$(( $(date +%s) - keep * 86400 ))" +%Y%m%d)
  for d in "$ROOT"/????-??-??; do
    [ -d "$d" ] || continue
    [ "$(echo "${d##*/}" | tr -d -)" -le "$cutoff" ] && rm -rf "$d"
  done
  today=$(date +%F)
  while [ "$(df -Pk "$ROOT" | awk 'NR == 2 { print $4 }')" -lt "$FREE_KB" ]; do
    d=$(ls -d "$ROOT"/????-??-?? 2>/dev/null | head -1)
    { [ -z "$d" ] || [ "${d##*/}" = "$today" ]; } && break
    rm -rf "$d"
  done
  find "$RUN/ids" -type f -mmin +30 -delete 2>/dev/null
  # Once a day: relearn each outdoor camera's mask (masks.py; a few seconds of CPU per camera, in the background).
  ml="$ROOT/.masks/.learned"
  if [ ! -e "$ml" ] || [ $(( $(date +%s) - $(stat -c %Y "$ml") )) -ge 86400 ]; then
    mkdir -p "$ROOT/.masks" && touch "$ml"
    ( nice -n 19 python3 /usr/local/bin/masks.py > "$ROOT/.masks/.log" 2>&1 ) &
  fi
}

# Mode "masks": relearn the outdoor cameras' masks now (masks.py), then remake every clip's moving thumbnail and box
# with them; log in $ROOT/.masks/.log.
if [ "$mode" = masks ]; then
  mkdir -p "$ROOT/.masks" && touch "$ROOT/.masks/.learned"
  nice -n 19 python3 /usr/local/bin/masks.py ${days:+--days "$days"} > "$ROOT/.masks/.log" 2>&1
  exec /usr/local/bin/history.sh - 0 - - - - repreviews "$keep"
fi
if [ "$mode" = previews ] || [ "$mode" = repreviews ]; then
  mkdir "$RUN/previews.lock" 2>/dev/null || exit 0
  for f in "$ROOT"/????-??-??/*.mp4; do
    [ -e "$f" ] || continue
    # The card's yellow box: every clip (Nest's too), missing ones (repreviews: all again).
    v=${f%.mp4}
    if [ "$mode" = repreviews ] || [ ! -e "$v.boxes.svg" ]; then
      nice -n 10 /usr/local/bin/boxes.sh "$f" "$v.boxes.svg" >/dev/null 2>&1 || rm -f "$v.boxes.svg"
    fi
    case "$f" in *.nest.mp4) continue ;; esac
    b=${f%.mp4}
    [ "$mode" = previews ] && [ -e "$b.webp" ] && continue
    src=$f; [ -s "$b.nest.mp4" ] && src="$b.nest.mp4"   # (preview.sh decides whether anything moved)
    # (remaking: a clip whose only movement is now masked loses its moving picture, the still shows instead)
    r=$(nice -n 10 /usr/local/bin/preview.sh "$src" "$b.webp.new" 2>/dev/null) && mv "$b.webp.new" "$b.webp" \
      || { r="none"; [ "$mode" = repreviews ] && rm -f "$b.webp"; }
    rm -f "$b.webp.new"
    echo "$(date +%FT%T) ${b##*/} ${src##*.m[01].} $r" >> "$ROOT/.previews.log"
  done
  rmdir "$RUN/previews.lock"
  exit 0
fi
if [ "$mode" = nest ]; then
  [ "$nest" != - ] && [ -n "$id" ] && nest_clip
  exit 0
fi
[ "$nest" != - ] && [ -n "$id" ] && ( nest_clip ) &

# One recording per camera: a later event joins the running one (its line in $RUN/<stream>.ev also keeps it going).
note() { echo "$t $k $z $id" >> "$RUN/$s.ev"; }
joined() { note; n=$(cat "$RUN/$s.t" 2>/dev/null); [ -n "$n" ] && started "$n"; }
if ! mkdir "$RUN/$s.lock" 2>/dev/null; then
  if [ $(( now - $(stat -c %Y "$RUN/$s.lock" 2>/dev/null || echo "$now") )) -gt $((MAX + 180)) ]; then
    rm -rf "$RUN/$s.lock"; mkdir "$RUN/$s.lock" 2>/dev/null || { joined; exit 0; }   # a recorder that died
  else
    joined; exit 0
  fi
fi
note
echo "$t" > "$RUN/$s.t"
started "$t"

day=$(date -d "@$t" +%F); dir="$ROOT/$day"; mkdir -p "$dir"
raw=$(mktemp /tmp/histraw.XXXXXX)
t0=$(date +%s); first=""
# mp4=all: with the camera's sound (Nest sends Opus; the plain stream.mp4 carries AAC only, so it came without sound)
curl -s -N -m $((MAX + 40)) -o "$raw" "$API/stream.mp4?src=$s&mp4=all" &
pid=$!
while kill -0 "$pid" 2>/dev/null; do
  sleep 1
  n=$(date +%s)
  [ -z "$first" ] && [ -s "$raw" ] && first=$n
  last=$(stat -c %Y "$RUN/$s.ev" 2>/dev/null || echo "$t0")
  [ $((n - t0)) -ge $MAX ] && break
  [ $((n - t0)) -ge $MIN ] && [ $((n - last)) -ge $TAIL ] && break
  [ -z "$first" ] && [ $((n - t0)) -ge 30 ] && break   # the camera never streamed
done
kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null
ev=$(mktemp /tmp/histev.XXXXXX)
mv "$RUN/$s.ev" "$ev" 2>/dev/null
rm -f "$RUN/$s.t"
rmdir "$RUN/$s.lock" 2>/dev/null   # the next event starts a new recording

late=$(( ${first:-$t0} - t )); [ "$late" -lt 0 ] && late=0
kinds=$(awk '{ print $2 }' "$ev" | awk 'NF && !seen[$0]++' | tr '\n' ',' | sed 's/,$//'); [ -z "$kinds" ] && kinds=$k
zones=$(awk '$3 != "-" && $3 != "" { print $3 }' "$ev" | awk '!seen[$0]++' | tr '\n' ',' | sed 's/,$//'); [ -z "$zones" ] && zones=$z
out="$dir/.out.$s.$$.mp4"; jpg="$dir/.thumb.$s.$$.jpg"; prev="$dir/.prev.$s.$$.webp"; bxs="$dir/.bxs.$s.$$.svg"
len=0; moving=m0
if [ -s "$raw" ] && nice -n 10 ffmpeg -hide_banner -loglevel error -y -i "$raw" -c:a aac -b:a 48k -ac 1 \
     -vf "fps=15,scale=-2:720,format=yuv420p" -c:v libx264 -preset veryfast -crf 29 -g 30 -movflags +faststart \
     -f mp4 "$out" 2>/dev/null && [ -s "$out" ]; then
  len=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$out" 2>/dev/null | cut -d. -f1); len=${len:-0}
  # How much of the picture changed, twice a second (follow.sh's motion test: grey, slight blur, a pixel counts
  # when it changed by more than 20 levels); YAVG = 255 x the share that changed. The first 1.5 s (Nest's garbled
  # start-up frames) and frames where over half the picture changed at once (a resolution step, night vision switching)
  # don't count. The thumbnail is the frame with the most movement.
  MOTION_MASK=$(mask_for "$s")
  # Nor do broken (flat grey) frames or the change back from them (follow.sh's flat_samples).
  flat=$(flat_samples "$out" 2)
  best=$(ffmpeg -hide_banner -i "$out" $(motion_inputs) -filter_complex "$(motion_graph "$out" 2 180),signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-" \
           -f null - 2>/dev/null \
         | awk -v flat="$flat" 'BEGIN { n = split(flat, F, " "); for (i = 1; i <= n; i++) bad[F[i]] = 1 }
                /^frame:/ { for (i = 1; i <= NF; i++) if ($i ~ /^pts_time:/) { split($i, a, ":"); pt = a[2] } }
                /YAVG=/ { split($0, b, "="); v = b[2] + 0; k = int(pt * 2 + 0.5)
                          if (pt >= 1.5 && v < 128 && v > m && !(k in bad) && !((k - 1) in bad)) { m = v; at = pt } }
                END { printf "%s %.2f", (at == "" ? "" : at), m + 0 }')
  at=${best% *}; peak=${best#* }
  moving=$(awk -v p="$peak" 'BEGIN { print (p > 0.8) ? "m1" : "m0" }')
  ok=no
  for sec in $at 3 $((len / 2)) 1; do
    [ -n "$sec" ] || continue
    thumb "$out" "$sec" "$jpg" && looks_real "$jpg" && { ok=yes; break; }
  done
  [ "$ok" = yes ] || thumb "$out" 1 "$jpg"
  # The moving thumbnail (the list's square picture) when anything moved, and where things moved (the card's yellow
  # box). Both get the camera and the kinds in a name: their file is still a temporary one.
  nm="000000.$s.$kinds"
  nice -n 10 /usr/local/bin/preview.sh "$out" "$prev" "$nm" >/dev/null 2>&1
  nice -n 10 /usr/local/bin/boxes.sh "$out" "$bxs" "$nm" >/dev/null 2>&1
fi
# No recording (the camera didn't stream): a plain dark thumbnail, so the event still shows.
[ -s "$jpg" ] || ffmpeg -hide_banner -loglevel error -y -f lavfi -i "color=c=0x1c1c1e:s=426x240" -frames:v 1 -q:v 5 "$jpg" 2>/dev/null
base="$dir/$(date -d "@$t" +%H%M%S).$s.$kinds.$zones.$late.$len.$moving"
[ -s "$out" ] && mv "$out" "$base.mp4"
[ -s "$prev" ] && mv "$prev" "$base.webp"
[ -s "$bxs" ] && [ -s "$base.mp4" ] && mv "$bxs" "$base.boxes.svg"
mv "$jpg" "$base.jpg"
for i in $(awk '$4 != "" { print $4 }' "$ev"); do echo "$base" > "$RUN/ids/$i.base"; done
fire "$day" "${base##*/}.jpg"
rm -f "$raw" "$ev" "$out" "$jpg" "$prev" "$bxs"
prune
