#!/usr/bin/env python3
"""masks.py [--root DIR] [--days YYYY-MM-DD,...] [stream ...]: learn where each outdoor camera "moves" all the time (a tree or bushes in the
wind) from its recent history clips, and save a mask that motion detection then ignores (otherwise a tree in the wind
keeps drawing the yellow box and the moving thumbnails to itself).

A passer-by crosses a spot in a second or two; leaves move in the same spot for much of a clip, in clip after clip.
So, per clip (2 samples a second, the first 1.5 s skipped, the motion test of follow.sh: grey, slight blur, a pixel
counts when it changed by more than 20 levels; averaged into a grid of ~64 x 36 cells, a cell "moved" when 3% of its
pixels did; a sample where over half the cells moved, a resolution step or night vision switching, doesn't count):
a cell is persistent if it moved in 40%+ of the samples. Across the camera's newest clips (at most 80, at least 8): a
cell is masked if it was persistent in 12%+ of them (and in 3 clips at least), then grown by one cell. Measured on a
real camera (29 clips): a tree's cells moved 40%+ of the time in 14-17% of the clips (the windy ones), the next
busiest spots (a street, a bush at the edge) in 3-7%: 12% masks just the tree (0.7% of the picture). If a mask would
cover more than 30% of the picture, the bar goes up (20%, 35%, 50%, 70% of clips); still too much: no mask.

Masks are kept: a cell stays masked for KEEP_DAYS after it last qualified, in <stream>.json; a tree moves only on
windy days, and a relearn over calm days would otherwise drop the mask.
--days limits the clips to those days' folders (to seed a mask from windy days).

Not for doorbells (people stand at the door in many clips) or indoor cameras (people sit in the same places): only
the cameras in the add-on's mask_cameras option (OUTDOOR). Writes <root>/.masks/<stream>.png (grid size; 255 = counts, 0 = ignored) and <stream>.txt (what was
learned), removes a mask that no longer holds. Prints one line per camera.
"""
import datetime
import glob
import json
import os
import subprocess
import sys

from PIL import Image

ROOT = os.environ.get("BN_ROOT", "/media/bestnest")
OUTDOOR = tuple(s for s in os.environ.get("BN_MASK_CAMERAS", "").split(",") if s)  # option mask_cameras
GH = 36
MAX_CLIPS, MIN_CLIPS = 80, 8
CELL_MOVED = 8          # of 255: ~3% of the cell's pixels changed
PERSISTENT = 0.40       # share of a clip's samples
BARS = (0.12, 0.20, 0.35, 0.50, 0.70)  # share of clips a cell was persistent in
MIN_PERSIST = 3         # clips, at least
MAX_AREA = 0.30
KEEP_DAYS = 30


def dims(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0:s=x", path], capture_output=True, text=True, timeout=30)
    try:
        w, h = (int(x) for x in r.stdout.strip().split("x")[:2])
        return w, h
    except ValueError:
        return None


def occupancy(path, gw, gh):
    """Share of samples in which each cell moved, or None (too short / unreadable)."""
    vf = ("fps=2,scale=-2:360,format=gray,gblur=sigma=1.5,tblend=all_mode=difference,"
          "lutyuv=y='if(gt(val\\,20)\\,255\\,0)'," f"scale={gw}:{gh}:flags=area")
    try:
        raw = subprocess.run(["nice", "-n", "19", "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path, "-vf", vf,
                              "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=180).stdout
    except subprocess.TimeoutExpired:
        return None
    n = gw * gh
    frames = [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)][3:]   # the first 1.5 s: Nest's start-up frames
    occ, used = [0] * n, 0
    for f in frames:
        moved = [i for i, v in enumerate(f) if v > CELL_MOVED]
        if len(moved) > n // 2:
            continue
        used += 1
        for i in moved:
            occ[i] += 1
    return [o / used for o in occ] if used >= 6 else None


def learn(root, stream, days=None):
    clips = sorted((p for p in glob.glob(f"{root}/????-??-??/*.{stream}.*.mp4") if not p.endswith(".nest.mp4")
                    and (not days or p.split("/")[-2] in days)),
                   key=lambda p: (p.split("/")[-2], os.path.basename(p)), reverse=True)[:MAX_CLIPS]
    size = dims(clips[0]) if clips else None
    if not size:
        return (None, set()), f"{stream}: no clips"
    w, h = size
    gw = max(8, round(GH * w / h))
    persist, used = [0] * (gw * GH), 0
    for p in clips:
        if dims(p) != size:
            continue   # another shape (the camera was changed): not comparable
        occ = occupancy(p, gw, GH)
        if occ is None:
            continue
        used += 1
        for i, o in enumerate(occ):
            if o >= PERSISTENT:
                persist[i] += 1
    if used < MIN_CLIPS:
        return (gw, set()), f"{stream}: {used} usable clips (need {MIN_CLIPS})"
    for bar in BARS:
        core = {i for i, c in enumerate(persist) if c >= max(MIN_PERSIST, bar * used)}
        grown = set()
        for i in core:
            x, y = i % gw, i // gw
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if 0 <= x + dx < gw and 0 <= y + dy < GH:
                        grown.add((y + dy) * gw + x + dx)
        if len(grown) <= MAX_AREA * gw * GH:
            break
    else:
        return (gw, set()), f"{stream}: {used} clips, persistent movement too widespread for a mask"
    if not core:
        return (gw, set()), f"{stream}: {used} clips, nothing moves all the time now"
    return (gw, core), f"{stream}: {used} clips, {len(core)} cells persistent in {int(bar * 100)}%+ of clips"


def grow(cells, gw):
    out = set()
    for i in cells:
        x, y = i % gw, i // gw
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if 0 <= x + dx < gw and 0 <= y + dy < GH:
                    out.add((y + dy) * gw + x + dx)
    return out


def main(argv):
    root = ROOT
    days = None
    while len(argv) > 1 and argv[0] in ("--root", "--days"):
        if argv[0] == "--root":
            root = argv[1]
        else:
            days = set(argv[1].split(","))
        argv = argv[2:]
    out = os.path.join(root, ".masks")
    os.makedirs(out, exist_ok=True)
    today = datetime.date.today()
    for stream in argv or OUTDOOR:
        (gw, core), note = learn(root, stream, days)
        png, state = os.path.join(out, f"{stream}.png"), os.path.join(out, f"{stream}.json")
        try:
            kept = json.load(open(state))
        except (OSError, ValueError):
            kept = {}
        if gw is None:   # no clips now: keep what was learned (it still expires after KEEP_DAYS)
            gw = (kept.get("grid") or [None])[0]
            if gw is None:
                print(note, flush=True)
                continue
        cells = kept.get("cells", {}) if kept.get("grid") == [gw, GH] else {}
        for i in core:
            cells[str(i)] = today.isoformat()
        cutoff = (today - datetime.timedelta(days=KEEP_DAYS)).isoformat()
        cells = {k: v for k, v in cells.items() if v >= cutoff}
        with open(state + ".tmp", "w") as f:
            json.dump({"grid": [gw, GH], "cells": cells}, f)
        os.replace(state + ".tmp", state)
        masked = grow({int(k) for k in cells}, gw)
        if not masked:
            for f in (png, png[:-4] + ".txt"):
                if os.path.exists(f):
                    os.remove(f)
            print(note + "; no mask", flush=True)
            continue
        img = Image.frombytes("L", (gw, GH), bytes(0 if i in masked else 255 for i in range(gw * GH)))
        tmp = os.path.join(out, f".{stream}.{os.getpid()}.png")
        img.save(tmp, "PNG")
        os.replace(tmp, png)
        xs, ys = [i % gw for i in masked], [i // gw for i in masked]
        note += (f"; mask {100 * len(masked) / (gw * GH):.1f}% of the picture (x {min(xs) / gw:.2f}-{(max(xs) + 1) / gw:.2f},"
                 f" y {min(ys) / GH:.2f}-{(max(ys) + 1) / GH:.2f}), cells last seen {min(cells.values())} to {max(cells.values())}")
        with open(png[:-4] + ".txt", "w") as f:
            f.write(note + "\n")
        print(note, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
