"""Has anything on the ground changed between two looks of the same camera? Answered here, without asking an AI.

The pictures are held against each other place by place, by what each place looks like and not by how bright it is, so
that a cloud or a lamp is no change. It is only good for saying "nothing changed": shadows that wander, a person, falling
leaves count as a change too, and then the AI is asked what it is. SAME is well under the smallest thing that was ever left
or taken on two weeks of a real porch (a flat envelope on concrete: 0.50); most looks at a quiet porch are under it.
"""
from __future__ import annotations

SIZE, CELL, TOP, SAME = (90, 120), 8, 0.35, 0.35   # px the pictures are made; px of a place; the share at the top that is left out; no change under this


def _last(path: str):
    from PIL import Image, ImageFilter
    with Image.open(path) as im:
        im.seek(getattr(im, "n_frames", 1) - 1)   # (a look is a few seconds long: how it ends)
        size = SIZE if im.height >= im.width else SIZE[::-1]
        return im.convert("L").resize(size).filter(ImageFilter.GaussianBlur(1))


def differs(before: str, now: str) -> float | None:
    """How different the three most changed places are: 0 = the same, 1 and more = something else. None: cannot be told."""
    try:
        a, b = _last(before), _last(now)
        if a.size != b.size:
            return None
        (w, h), p, q, n, out = a.size, a.load(), b.load(), CELL * CELL, []
        for y in range(int(h * TOP), h - CELL + 1, CELL):
            for x in range(0, w - CELL + 1, CELL):
                u = [p[x + i, y + j] for j in range(CELL) for i in range(CELL)]
                v = [q[x + i, y + j] for j in range(CELL) for i in range(CELL)]
                mu, mv = sum(u) / n, sum(v) / n
                u, v = [k - mu for k in u], [k - mv for k in v]
                most = max(sum(k * k for k in u), sum(k * k for k in v)) / n
                out.append((sum((k - m) ** 2 for k, m in zip(u, v)) / n) ** 0.5 / (8 + most ** 0.5))
        return sum(sorted(out, reverse=True)[:3]) / 3
    except Exception:  # noqa: BLE001 - no picture library, a broken file: then it is not known, and the AI is asked
        return None
