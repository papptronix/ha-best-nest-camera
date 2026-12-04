# Sourced by history.sh.

# A real picture, not one of Nest's flat grey frames (sent while a stream starts or switches resolution): the whole
# frame and its bottom third (a half-decoded frame is grey at the bottom) must each show some light-and-dark range.
looks_real() {
  for vf in "scale=64:-2" "crop=iw:ih/3:0:ih*2/3,scale=64:-2"; do
    r=$(ffmpeg -hide_banner -i "$1" -vf "$vf,signalstats,metadata=print" -f null - 2>&1 \
        | awk -F= '/YLOW/ {lo=$2} /YHIGH/ {hi=$2} END {print hi - lo}')
    [ -n "$r" ] && [ "$r" -ge 12 ] || return 1
  done
  return 0
}
