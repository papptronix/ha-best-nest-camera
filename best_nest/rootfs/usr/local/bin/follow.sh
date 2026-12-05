#!/bin/sh
# follow.sh: sourced by preview.sh (the history's moving thumbnails), boxes.sh and history.sh: motion measured in a
# clip, a crop that follows what moved (like the Nest app), and the yellow box around it.
#
# follow_path <clip> <start s> <length s> <frames> <frame rate> <aspect w/h> <min crop height, share of the picture>
# A crop that follows what moved and zooms with it, frame by frame, matching the size of what it tracks. Prints, in
# 720-high pixels:
#   "<outer w> <outer h> <outer x,...> <outer y,...> <zoom,...> <inner x,...> <inner y,...> <samples with movement>/<samples>"
# (ffmpeg can't change a crop's size mid-video: a fixed outer crop, the largest one needed, follows the centre, and
# zoompan picks each frame's own crop inside it; follow_crop builds the filters).
# - where it moved: 4 samples a second (grey, slight blur, a pixel counts when it changed by more than 20 levels, as
#   history.sh; cropdetect, reset every sample, finds the rows and columns where ~1% changed), 360 high,
#   narrowed to where the thing was at each sample (motion_objects); a sample where nothing moved, or far more than
#   usual (2.5x the median + 20 px), doesn't count;
# - size: each frame's crop is 1.6x the size of what moved then, in the crop's shape (aspect = width / height), at least
#   <min> of the picture's height, at most the whole picture. Sizes are steadied so the zoom glides: each sample takes
#   the median of itself and two neighbours each side, frames interpolate between samples and average over ~1.6 s, and
#   the zoom changes by at most 1.8x a second (a night clip swung 1.4x -> 3x -> 1x within its 1.5 s loop);
# - centre: from the samples just before and after each frame (frame k at k / rate s), smoothed over neighbouring
#   frames, kept inside the picture. Nothing moved at all: the whole picture.
MOVED="gblur=sigma=1.5,tblend=all_mode=difference,lutyuv=y='if(gt(val\,20)\,255\,0)'"

# Learned masks (masks.py): areas of an outdoor camera that move all the time (a tree in the wind) and are
# ignored. A script sets MOTION_MASK=$(mask_for <stream>) before measuring motion; motion_graph / motion_inputs apply it.
MASKS=${MASKS:-${BN_ROOT:-/media/bestnest}/.masks}
mask_for() { [ -n "$1" ] && [ -s "$MASKS/$1.png" ] && echo "$MASKS/$1.png"; return 0; }
# motion_inputs: the mask as ffmpeg's second input (after the clip's -i), or nothing.
motion_inputs() { [ -n "$MOTION_MASK" ] && [ -s "$MOTION_MASK" ] && printf '%s\n' -loop 1 -i "$MOTION_MASK"; return 0; }
# motion_graph <clip> <fps> <height>: a -filter_complex giving the changed pixels (255) at that height, the masked
# areas black. With a mask both are scaled to the same explicit width (blend needs equal sizes).
motion_graph() {
  if [ -n "$MOTION_MASK" ] && [ -s "$MOTION_MASK" ]; then
    _w=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$1" 2>/dev/null \
         | awk -F x -v H="$3" '{ if ($2 > 0) print int($1 * H / $2 / 2 + 0.5) * 2; else print int(H * 16 / 9 / 2) * 2 }')
    echo "[0:v]fps=$2,scale=$_w:$3,format=gray,$MOVED[mv];[1:v]format=gray,scale=$_w:$3:flags=neighbor[mk];[mv][mk]blend=all_mode=multiply:shortest=1"
  else
    echo "[0:v]fps=$2,scale=-2:$3,format=gray,$MOVED"
  fi
}

# motion_track <clip> [<start s> <length s>]: where it moved, 4 samples a second (see above), 360 high:
# "<t> x1 y1 x2 y2" per sample (the change from t - 0.25 to t), or "<t> -" when nothing moved then.
# flat_samples <clip> <fps> [<start s> <length s>]: the samples (round(t x fps)) whose frame has almost no detail: a
# broken stretch of the stream (data lost, the picture decays to flat grey for a few seconds) or a black frame. Their
# changes, and the change back out of them, aren't movement. (A grey stretch had a 10-90 % brightness spread of 0-7,
# the clip's good frames 60-82.)
flat_samples() {
  _fs=""; [ -n "$3" ] && _fs="-ss $3 -t $4"
  ffmpeg -hide_banner $_fs -i "$1" -vf "fps=$2,scale=-2:180,signalstats,metadata=print:file=-" -f null - 2>/dev/null \
  | awk -v r="$2" '/pts_time:/ { for (i = 1; i <= NF; i++) if ($i ~ /^pts_time:/) { split($i, a, ":"); t = a[2] } }
       /YLOW=/ { split($0, b, "="); lo = b[2] }
       /YHIGH=/ { split($0, c, "="); if (c[2] - lo < 15) printf "%d ", int(t * r + 0.5) }'
}

motion_track() {
  _seek=""; [ -n "$2" ] && _seek="-ss $2 -t $3"   # numbers only: split on purpose
  _flat=$(flat_samples "$1" 4 $2 $3)
  ffmpeg -hide_banner $_seek -i "$1" $(motion_inputs) \
    -filter_complex "$(motion_graph "$1" 4 360),cropdetect=limit=3:round=2:reset=1:skip=0" -f null - 2>&1 \
  | awk -v flat="$_flat" 'BEGIN { n = split(flat, F, " "); for (i = 1; i <= n; i++) bad[F[i]] = 1 }
         /cropdetect/ && / x1:/ { for (i = 1; i <= NF; i++) { split($i, a, ":"); v[a[1]] = a[2] }
           k = int(v["t"] * 4 + 0.5)
           if ((k in bad) || ((k - 1) in bad)) print v["t"], "-"   # a broken frame, or the change back from one
           else if (v["x2"] + 0 > v["x1"] + 0 && v["y2"] + 0 > v["y1"] + 0) print v["t"], v["x1"], v["y1"], v["x2"], v["y2"]
           else print v["t"], "-" }'
}

# motion_objects <width>x<height> (stdin: motion_track's lines): where the moving thing was at each sample's time,
# "<t> x1 y1 x2 y2" or "<t> -". A change region spans where it was AND where it went (a figure walking
# 30 px per quarter second gave a box 2.5x its width); the overlap of two consecutive regions (t-0.25 -> t and
# t -> t+0.25) is where it was at t, exactly for steady movement. Without a next region (the movement's last sample),
# or when they barely overlap, the region itself. Where a movement starts, the first region is also given 1/8 s
# earlier (it covers where the thing came from: the first box otherwise sat 6 px ahead of it). A region over half the
# picture (a resolution step, night vision switching) doesn't count.
motion_objects() {
  awk -v dims="$1" '
    function mx(a, b) { return (a > b) ? a : b }
    function mn(a, b) { return (a < b) ? a : b }
    NF { n++; T[n] = $1; ok[n] = ($2 != "-"); if (ok[n]) { X1[n] = $2; Y1[n] = $3; X2[n] = $4; Y2[n] = $5 } }
    END {
      split(dims, z, "x"); W3 = int(z[1] * 360 / z[2] / 2 + 0.5) * 2
      for (i = 1; i <= n; i++) if (ok[i] && (X2[i] - X1[i]) * (Y2[i] - Y1[i]) > 0.5 * W3 * 360) ok[i] = 0
      for (i = 1; i <= n; i++) {
        if (!ok[i]) { print T[i], "-"; continue }
        # A movement starting: also where it came from, 1/8 s earlier (the region itself spans both places).
        if (i == 1 || !ok[i - 1]) print T[i] - 0.125, X1[i], Y1[i], X2[i], Y2[i]
        a1 = X1[i]; b1 = Y1[i]; a2 = X2[i]; b2 = Y2[i]
        if (i < n && ok[i + 1]) {
          c1 = mx(a1, X1[i + 1]); d1 = mx(b1, Y1[i + 1]); c2 = mn(a2, X2[i + 1]); d2 = mn(b2, Y2[i + 1])
          if (c2 - c1 >= 4 && d2 - d1 >= 4) { a1 = c1; b1 = d1; a2 = c2; b2 = d2 }
        }
        print T[i], a1, b1, a2, b2
      }
    }'
}

follow_path() {
  _in=$1; _ss=$2; _len=$3; _frames=$4; _rate=$5; _aspect=$6; _min=$7
  _dims=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$_in" 2>/dev/null)
  _track=$(motion_track "$_in" "$_ss" "$_len" | motion_objects "${_dims:-1280x720}")
  printf '%s\n' "$_track" | awk -v dims="${_dims:-1280x720}" -v F="$_frames" -v rate="$_rate" -v A="$_aspect" -v minf="$_min" -v shape="$FOLLOW_SHAPE" '
    function med5(q,   i, j, c, v, t) {   # median size of sample q and of two neighbours with movement each side
      c = 0; for (i = q - 2; i <= q + 2; i++) if (i >= 1 && i <= m) v[++c] = sz[idx[i]]
      for (i = 2; i <= c; i++) { t = v[i]; for (j = i - 1; j >= 1 && v[j] > t; j--) v[j + 1] = v[j]; v[j + 1] = t }
      return v[int((c + 1) / 2)]
    }
    function clamp(v, lo, hi) { return (v < lo) ? lo : ((v > hi) ? hi : v) }
    NF { n++; ok[n] = ($2 != "-"); tc[n] = $1   # where it was at t (motion_objects)
         if (ok[n]) { cx[n] = ($2 + $4) / 2; cy[n] = ($3 + $5) / 2; sz_w[n] = $4 - $2; sz_h[n] = $5 - $3
                      sz[n] = ($5 - $3 > ($4 - $2) / A) ? $5 - $3 : ($4 - $2) / A } }   # height the crop needs
    END {
      split(dims, z, "x"); H = 360; W = int(z[1] * H / z[2] / 2 + 0.5) * 2
      # FOLLOW_SHAPE=person (a person event): follow only person-shaped movement, at least about as tall as wide and
      # under a quarter of the picture (a passing car is a wide, short box: without this a preview could follow a car
      # instead of the person walking past).
      if (shape == "person") for (i = 1; i <= n; i++) if (ok[i] && (sz_h[i] < 0.8 * sz_w[i] || sz_w[i] * sz_h[i] > 0.25 * W * H)) ok[i] = 0
      maxh = (W / A < H) ? W / A : H; minh = H * minf; if (minh > maxh) minh = maxh
      k = 0; for (i = 1; i <= n; i++) if (ok[i]) s[++k] = sz[i]
      for (i = 2; i <= k; i++) { v = s[i]; for (j = i - 1; j >= 1 && s[j] > v; j--) s[j + 1] = s[j]; s[j + 1] = v }
      med = k ? s[int((k + 1) / 2)] : 0
      for (i = 1; i <= n; i++) if (ok[i] && sz[i] > 2.5 * med + 20) ok[i] = 0
      m = 0; for (i = 1; i <= n; i++) if (ok[i]) idx[++m] = i
      good = m
      for (q = 1; q <= m; q++) ss[idx[q]] = med5(q)
      for (j = 0; j < F; j++) {
        if (!good) { X[j] = W / 2; Y[j] = H / 2; S[j] = maxh; continue }
        t = j / rate; lo = 0; hi = 0
        for (i = 1; i <= n; i++) if (ok[i]) { if (tc[i] <= t) lo = i; else if (!hi) hi = i }
        if (lo && hi) { f = (t - tc[lo]) / (tc[hi] - tc[lo])
                        X[j] = cx[lo] + f * (cx[hi] - cx[lo]); Y[j] = cy[lo] + f * (cy[hi] - cy[lo]); S[j] = ss[lo] + f * (ss[hi] - ss[lo]) }
        else { d = lo ? lo : hi; X[j] = cx[d]; Y[j] = cy[d]; S[j] = ss[d] }
      }
      R = int(rate * 0.8 + 0.5); if (R < 1) R = 1   # size averaged over ~1.6 s
      lim = exp(log(1.8) / rate)   # and the zoom changes by at most 1.8x a second (of the clip)
      CH = 0
      for (j = 0; j < F; j++) {
        a = (j > 0) ? j - 1 : j; c = (j < F - 1) ? j + 1 : j
        XS[j] = (X[a] + 2 * X[j] + X[c]) / 4; YS[j] = (Y[a] + 2 * Y[j] + Y[c]) / 4
        sum = 0; cnt = 0; for (q = j - R; q <= j + R; q++) if (q >= 0 && q < F) { sum += S[q]; cnt++ }
        ch[j] = good ? clamp(1.6 * sum / cnt, minh, maxh) : maxh
      }
      for (j = 1; j < F; j++) ch[j] = clamp(ch[j], ch[j - 1] / lim, ch[j - 1] * lim)
      for (j = F - 2; j >= 0; j--) ch[j] = clamp(ch[j], ch[j + 1] / lim, ch[j + 1] * lim)
      for (j = 0; j < F; j++) if (ch[j] > CH) CH = ch[j]
      CH = int(CH / 2) * 2; CW = int(CH * A / 2) * 2; if (CW > W) CW = W   # the outer crop: the largest needed
      for (j = 0; j < F; j++) {
        h = (ch[j] > CH) ? CH : ch[j]; w = h * A
        bx = clamp(XS[j] - CW / 2, 0, W - CW); by = clamp(YS[j] - CH / 2, 0, H - CH)
        sx = clamp(XS[j] - w / 2, 0, W - w); sy = clamp(YS[j] - h / 2, 0, H - h)
        sep = j ? "," : ""
        bxs = bxs sep int(bx) * 2; bys = bys sep int(by) * 2; zs = zs sep sprintf("%.3f", CH / h)
        oxs = oxs sep int(clamp(sx - int(bx), 0, CW - w)) * 2; oys = oys sep int(clamp(sy - int(by), 0, CH - h)) * 2
      }
      printf "%d %d %s %s %s %s %s %d/%d", CW * 2, CH * 2, bxs, bys, zs, oxs, oys, good, n
    }'
}

# follow_crop <follow_path output> <output WxH> <frame rate>: the filters for it, to put after
# "fps=<rate>,scale=-2:720": the outer crop following the centre, then zoompan (one frame out per frame in) taking each
# frame's own crop inside it and scaling it to the output size. Frame n's values are picked by a balanced tree of
# if(lt(n,k),...,...) (ffmpeg refuses expressions nested ~100 deep: one if per frame failed for a 17 s clip).
FOLLOW_TREE='function b(lo, hi,   mid) { if (lo >= hi) return v[lo]; mid = int((lo + hi + 1) / 2)
               return "if(lt(" var "," (mid - 1) ")," b(lo, mid - 1) "," b(mid, hi) ")" }
             { n = split($0, v, ","); print b(1, n) }'
follow_crop() {
  _o=$2; _r=$3
  set -- $1
  _t() { echo "$1" | awk -v var="$2" "$FOLLOW_TREE"; }
  echo "crop=$1:$2:'min($(_t "$3" n),iw-$1)':'min($(_t "$4" n),ih-$2)',zoompan=z='$(_t "$5" on)':x='$(_t "$6" on)':y='$(_t "$7" on)':d=1:s=$_o:fps=$_r"
}

# box_filters <clip> [<width>x<height>]: the yellow box around what moved, as ffmpeg drawbox filters (one per frame,
# each on for its own frame time) for a picture of that size (default: the clip's own), to apply to the clip's frames
# before any change of frame rate. Nothing (empty) when nothing moved. Wherever a yellow box is drawn, it moves and
# adapts to the motion.
# The box follows what moved and matches its size: 4 times a second, where the moving thing was (motion_track +
# motion_objects), each side padded by 8% of itself + 3 px, moving smoothly between those moments frame by frame; it
# stays up for up to half a second while the movement pauses, from 1/8 s before it starts; specks don't count.
box_filters() {
  _in=$1
  _dims=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$_in" 2>/dev/null)
  [ -n "$_dims" ] || return 0
  _to=${2:-$_dims}
  _fps=$(ffprobe -v error -select_streams v:0 -show_entries stream=avg_frame_rate -of csv=p=0 "$_in" 2>/dev/null)
  motion_track "$_in" | motion_objects "$_dims" | awk -v dims="$_dims" -v to="$_to" -v fps="${_fps:-10/1}" '
    function at(t,   j, lo, hi, u) {   # the box at time t into A1 B1 A2 B2 (1 if there is one)
      lo = 0; hi = 0
      for (j = 1; j <= m; j++) { if (T[q[j]] <= t) lo = q[j]; else { hi = q[j]; break } }
      if (lo && hi && T[hi] - T[lo] <= 0.75) u = (t - T[lo]) / (T[hi] - T[lo])
      else if (lo && t - T[lo] <= 0.5) { hi = lo; u = 0 }
      else if (hi && T[hi] - t <= 0.125) { lo = hi; u = 0 }
      else return 0
      A1 = X1[lo] + u * (X1[hi] - X1[lo]); B1 = Y1[lo] + u * (Y1[hi] - Y1[lo])
      A2 = X2[lo] + u * (X2[hi] - X2[lo]); B2 = Y2[lo] + u * (Y2[hi] - Y2[lo])
      return 1
    }
    NF { n++; T[n] = $1; ok[n] = ($2 != "-"); if (ok[n]) { X1[n] = $2; Y1[n] = $3; X2[n] = $4; Y2[n] = $5 } }
    END {
      split(dims, z, "x"); W3 = int(z[1] * 360 / z[2] / 2 + 0.5) * 2
      split(to, o, "x"); W = o[1]; H = o[2]; sx = W / W3; sy = H / 360
      split(fps, f, "/"); r = (f[2] > 0) ? f[1] / f[2] : f[1]; if (r < 1 || r > 60) r = 10; dt = 1 / r
      th = int(H / 180); if (th < 3) th = 3
      for (i = 1; i <= n; i++) if (ok[i] && X2[i] - X1[i] < 4 && Y2[i] - Y1[i] < 4) ok[i] = 0   # specks
      m = 0; for (i = 1; i <= n; i++) if (ok[i]) q[++m] = i
      if (!m) exit
      # Every frame: the box between the moments just before and after it (at most 0.75 s apart: one missed sample),
      # held 0.5 s after the last one, from 1/8 s before the first; the span from 0.06 s before to 0.06 s after the
      # frame, so it stretches along the movement (the 4-a-second samples land a little after their time: a figure
      # walking left to right stuck out 1-3 px behind the box).
      end = T[n] + 0.25; k = 0
      for (fr = 0; fr * dt <= end; fr++) {
        t = fr * dt
        g = at(t - 0.06); if (g) { a1 = A1; b1 = B1; a2 = A2; b2 = B2 }
        if (at(t + 0.06)) {
          if (g) { if (A1 < a1) a1 = A1; if (B1 < b1) b1 = B1; if (A2 > a2) a2 = A2; if (B2 > b2) b2 = B2 }
          else { a1 = A1; b1 = B1; a2 = A2; b2 = B2; g = 1 }
        }
        if (!g) continue
        px = 0.08 * (a2 - a1) + 3; py = 0.08 * (b2 - b1) + 3   # each side padded by its own size
        x = (a1 - px) * sx; y = (b1 - py) * sy; w = (a2 - a1 + 2 * px) * sx; h = (b2 - b1 + 2 * py) * sy
        if (x < 0) { w += x; x = 0 } if (y < 0) { h += y; y = 0 } if (x + w > W) w = W - x; if (y + h > H) h = H - y
        printf "%sdrawbox=x=%d:y=%d:w=%d:h=%d:color=yellow@0.9:t=%d:enable=\047gte(t,%.3f)*lt(t,%.3f)\047", (k++ ? "," : ""), x, y, w, h, th, t - dt / 2, t + dt / 2
      }
    }'
}
