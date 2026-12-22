#!/usr/bin/env python3
"""Look for drawing flaws in font.json, glyph by glyph, on the merged outlines build.py makes.

Flags:
  lines     ink top / bottom that is not on a metric line (top, x-height, baseline, descender)
  step      a straight outline edge shorter than 1/3 grid step (a ledge, sliver or peak)
  spike     a convex outline corner sharper than 75 degrees
  notch     a concave outline corner sharper than 75 degrees
  counter   an inside space narrower than the stroke
  lean      a straight edge within 4 degrees of horizontal or vertical (a sliver from a near miss)
Usage: audit.py [chars] [--font path/to/font.json]      (default: every glyph of font.json)
"""
import json
import math
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402
from fontTools.pens.basePen import BasePen  # noqa: E402


class Segs(BasePen):
    """Contours as lists of segments: ("L", p0, p1) or ("C", p0, ..., p3)."""

    def __init__(self):
        super().__init__(None)
        self.contours, self.cur, self.start = [], None, None

    def _moveTo(self, p):
        self.contours.append([])
        self.cur = self.start = p

    def _lineTo(self, p):
        self.contours[-1].append(("L", self.cur, p))
        self.cur = p

    def _curveToOne(self, a, b, c):
        self.contours[-1].append(("C", self.cur, a, b, c))
        self.cur = c

    def _closePath(self):
        if self.cur != self.start and math.dist(self.cur, self.start) > 1e-6:
            self.contours[-1].append(("L", self.cur, self.start))


def tangent_in(seg):   # direction arriving at the segment's end
    p = seg[-1]
    for q in reversed(seg[1:-1]):
        if math.dist(p, q) > 1e-6:
            return unit(q, p)
    return unit(seg[1], p)


def tangent_out(seg):  # direction leaving the segment's start
    p = seg[1]
    for q in seg[2:]:
        if math.dist(p, q) > 1e-6:
            return unit(p, q)
    return (0.0, 0.0)


def unit(a, b):
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d) if d > 1e-9 else (0.0, 0.0)


def area(contour):
    pts = [s[1] for s in contour]
    return sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(pts, pts[1:] + pts[:1])) / 2


def audit(ch, strokes, P):
    g, T = P["step"], P["thickness"]
    rec = build.glyph_outline(strokes, P)
    if rec is None:
        return ["no outline"]
    pen = Segs()
    rec.replay(pen)
    out = []
    x0, y0, x1, y1 = build.bounds(rec)
    tops = {P["ascender"] * g, P["capHeight"] * g, P["xHeight"] * g}
    bots = {0, P["descender"] * g}
    accented = ch in "ijĳ!?;:¡¿" or len(unicodedata.decomposition(ch).split()) > 1 or unicodedata.category(ch) == "Mn"
    symbol = not ch.isalnum()  # punctuation and symbols sit between the lines by design
    if not any(abs(y1 - t) < 1 for t in tops) and not (accented or symbol):
        out.append(f"lines: top at {y1 / g:.2f} steps")
    if not any(abs(y0 - b) < 1 for b in bots) and not symbol:
        out.append(f"lines: bottom at {y0 / g:.2f} steps")
    for c in pen.contours:
        hole = area(c) < 0
        for i, seg in enumerate(c):
            if seg[0] == "L":
                L = math.dist(seg[1], seg[2])
                if L < g / 3:
                    out.append(f"step: {L:.1f}u edge at ({seg[1][0] / g:.2f}, {seg[1][1] / g:.2f})")
                ang = math.degrees(math.atan2(abs(seg[2][1] - seg[1][1]), abs(seg[2][0] - seg[1][0])))
                if L > 2 and (0.01 < ang < 4 or 86 < ang < 89.99):
                    out.append(f"lean: edge {ang:.1f} deg at ({seg[1][0] / g:.2f}, {seg[1][1] / g:.2f})")
            nxt = c[(i + 1) % len(c)]
            a, b = tangent_in(seg), tangent_out(nxt)
            turn = math.degrees(math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]))
            interior = 180 - abs(turn)
            convex = (turn > 0) != hole  # outer contours run ccw: a left turn is convex
            p = seg[-1]
            if interior < 75 and abs(turn) > 1:
                kind = "spike" if convex else "notch"
                out.append(f"{kind}: {interior:.0f} deg corner at ({p[0] / g:.2f}, {p[1] / g:.2f})")
        if hole:
            xs = [s[1][0] for s in c]
            ys = [s[1][1] for s in c]
            w, h = max(xs) - min(xs), max(ys) - min(ys)
            if min(w, h) < T * 0.99:
                out.append(f"counter: {w / g:.2f} x {h / g:.2f} steps")
    return out


def main():
    args = sys.argv[1:]
    src = HERE / "font.json"
    if "--font" in args:
        i = args.index("--font")
        src = Path(args[i + 1])
        del args[i:i + 2]
    data = json.loads(Path(src).read_text())
    P = data["params"]
    G = build.Glyphs(data["glyphs"], P)
    only = args[0] if args else None
    n = 0
    for ch in data["glyphs"]:
        strokes = G.strokes(ch)
        if only and ch not in only or not strokes:
            continue
        issues = audit(ch, strokes, P)
        if issues:
            n += 1
            print(f"{ch}: " + "; ".join(issues))
    print(f"-- {n} glyphs with findings")


if __name__ == "__main__":
    main()
