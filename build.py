#!/usr/bin/env python3
"""Compile font.json (strokes on a grid) into OTF, TTF and WOFF2.

Stroke model (coordinates in grid steps, y up):
  line: {"t": "line", "a": [x, y], "b": [x, y]}   a == b is a dot
  arc:  {"t": "arc", "c": [x, y], "a": q, "s": n}  start angle q*90 deg (0 = east),
                                                    sweep n*90 deg counter-clockwise, n in 1..4
Every stroke is a pen of width T traced along that skeleton. Each glyph's outline is the
union of its strokes. Advance width = ink width + T, with T/2 on each side, so the gap
between the ink of two neighbouring glyphs is exactly T.

A glyph can also be built from other glyphs (accented letters):
  "components": [{"g": "a"}, {"g": "\u0301", "dy": 7, "dx": 2}]
Each component is that glyph's strokes moved by (dx, dy) grid steps. Without dx, every component
after the first is centred on the first one's ink (to the nearest half step). The glyph's own
"strokes" are drawn on top. Combining marks (Unicode category Mn) get zero width and are placed
on letters with a GPOS mark feature; digits also get tabular forms (tnum).

Usage: build.py [font.json] [outdir]
"""
import json
import math
import sys
import unicodedata
from pathlib import Path

import pathops
from fontTools.agl import UV2AGL
from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.reverseContourPen import ReverseContourPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

K = 4 / 3 * math.tan(math.pi / 8)  # cubic handle length for a 90 degree arc


def d(theta):
    return math.cos(theta), math.sin(theta)


def add(p, q, s=1.0):
    return p[0] + q[0] * s, p[1] + q[1] * s


class Contour:
    """Builds one closed contour out of lines and circular arcs."""

    def __init__(self):
        self.ops = []  # ("M", p) ("L", p) ("C", c1, c2, p)
        self.cur = None

    def move(self, p):
        self.ops.append(("M", p))
        self.cur = p

    def line(self, p):
        if self.cur is None:
            self.move(p)
        elif math.dist(p, self.cur) > 1e-9:
            self.ops.append(("L", p))
            self.cur = p

    def arc(self, c, r, t0, t1):
        """Arc around c from angle t0 to t1 (radians), ccw if t1 > t0, in pieces <= 90 deg."""
        start = add(c, d(t0), r)
        self.line(start) if self.cur is not None else self.move(start)
        n = max(1, math.ceil(abs(t1 - t0) / (math.pi / 2) - 1e-9))
        step = (t1 - t0) / n
        k = 4 / 3 * math.tan(step / 4)
        for i in range(n):
            a0, a1 = t0 + i * step, t0 + (i + 1) * step
            p0, p1 = add(c, d(a0), r), add(c, d(a1), r)
            c1 = (p0[0] - k * r * math.sin(a0), p0[1] + k * r * math.cos(a0))
            c2 = (p1[0] + k * r * math.sin(a1), p1[1] - k * r * math.cos(a1))
            self.ops.append(("C", c1, c2, p1))
            self.cur = p1

    def draw(self, pen):
        for op in self.ops:
            if op[0] == "M":
                pen.moveTo(op[1])
            elif op[0] == "L":
                pen.lineTo(op[1])
            else:
                pen.curveTo(op[1], op[2], op[3])
        pen.closePath()


def stroke_contours(st, P):
    """Outline contours (all ccw, holes cw) for one stroke, in font units."""
    g, R, h, cap = P["step"], P["radius"] * P["step"], P["thickness"] / 2, P["cap"]
    out = []
    if st["t"] == "line":
        a = (st["a"][0] * g, st["a"][1] * g)
        b = (st["b"][0] * g, st["b"][1] * g)
        L = math.dist(a, b)
        if L < 1e-9:  # dot
            c = Contour()
            if cap == "round":
                c.arc(a, h, 0, 2 * math.pi)
            else:
                for dx, dy in ((h, -h), (h, h), (-h, h), (-h, -h)):
                    c.line((a[0] + dx, a[1] + dy))
            return [c]
        if cap == "butt":  # flat ends are cut along the grid: horizontal on steep lines, vertical on flat ones
            o = flat_end_offset(a, b, h)
            return [polygon([add(a, o), add(b, o), add(b, o, -1), add(a, o, -1)])]
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        n = (-u[1], u[0])
        th = math.atan2(u[1], u[0])
        if cap == "square":
            a, b = add(a, u, -h), add(b, u, h)
        c = Contour()
        c.move(add(a, n, -h))
        c.line(add(b, n, -h))
        if cap == "round":
            c.arc(b, h, th - math.pi / 2, th + math.pi / 2)
        else:
            c.line(add(b, n, h))
        c.line(add(a, n, h))
        if cap == "round":
            c.arc(a, h, th + math.pi / 2, th + 3 * math.pi / 2)
        return [c]

    # arc
    C = (st["c"][0] * g, st["c"][1] * g)
    t0 = st["a"] * math.pi / 2
    t1 = t0 + st["s"] * math.pi / 2
    ro, ri = R + h, R - h
    if ri <= 0:
        raise ValueError("thickness must be smaller than the circle's diameter")
    if st["s"] >= 4:
        outer, inner = Contour(), Contour()
        outer.arc(C, ro, 0, 2 * math.pi)
        inner.arc(C, ri, 2 * math.pi, 0)
        return [outer, inner]
    c = Contour()
    c.arc(C, ro, t0, t1)
    p1 = add(C, d(t1), R)
    if cap == "round":
        c.arc(p1, h, t1, t1 + math.pi)
    elif cap == "square":
        tg = d(t1 + math.pi / 2)
        c.line(add(add(C, d(t1), ro), tg, h))
        c.line(add(add(C, d(t1), ri), tg, h))
    c.line(add(C, d(t1), ri))
    c.arc(C, ri, t1, t0)
    p0 = add(C, d(t0), R)
    if cap == "round":
        c.arc(p0, h, t0 + math.pi, t0 + 2 * math.pi)
    elif cap == "square":
        tg = d(t0 + math.pi / 2)
        c.line(add(add(C, d(t0), ri), tg, -h))
        c.line(add(add(C, d(t0), ro), tg, -h))
    return [c]


def flat_end_offset(a, b, h):
    """Half of a flat line end, cut horizontally (steep line) or vertically (flat line),
    sized so the stroke stays exactly 2h thick measured across the line."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy)
    return (h * L / abs(dy), 0.0) if abs(dy) >= abs(dx) else (0.0, h * L / abs(dx))


def polygon(pts):
    """Closed straight-sided contour, turned counter-clockwise."""
    area = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(pts, pts[1:] + pts[:1]))
    if area < 0:
        pts = pts[::-1]
    c = Contour()
    for p in pts:
        c.line(p)
    return c


def stroke_ends(st, P):
    """Flat ends of a stroke: (point, direction into the stroke, the two corners of the cut,
    whether the stroke runs along the grid there: straight lines and arc ends do, diagonals don't)."""
    g, h, R = P["step"], P["thickness"] / 2, P["radius"] * P["step"]
    if st["t"] == "line":
        a = (st["a"][0] * g, st["a"][1] * g)
        b = (st["b"][0] * g, st["b"][1] * g)
        L = math.dist(a, b)
        if L < 1e-9:
            return []
        o = flat_end_offset(a, b, h)
        u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
        axis = abs(a[0] - b[0]) < 1e-9 or abs(a[1] - b[1]) < 1e-9
        return [(a, u, (add(a, o), add(a, o, -1)), axis),
                (b, (-u[0], -u[1]), (add(b, o), add(b, o, -1)), axis)]
    if st["s"] >= 4:
        return []
    C = (st["c"][0] * g, st["c"][1] * g)
    out = []
    for q, sign in ((st["a"], 1), (st["a"] + st["s"], -1)):
        c = (round(math.cos(q * math.pi / 2)), round(math.sin(q * math.pi / 2)))
        p = add(C, c, R)
        u = (-c[1] * sign, c[0] * sign)  # tangent pointing into the arc
        out.append((p, u, (add(p, c, h), add(p, c, -h)), True))
    return out


MITER_LIMIT = 4  # miter tip at most 4 half-thicknesses from the corner, else bevel


def joints(strokes, P):
    """What happens where exactly two flat stroke ends meet on one point at an angle:
      - a diagonal meeting a grid-aligned stroke at an acute angle (Z, 7): the diagonal is trimmed
        to the other stroke's end, so it cannot poke out past it -> clips[i] = [(point, normal)]
      - nothing when two diagonals' cuts form one straight edge (v on the baseline, ^ at the top).
      - everything else is joined like one path (e, s, ?, &): a diagonal's end there is cut square
        to the stroke instead of along the grid, so its cut cannot stick out past the joint
        -> squares[i] = {end point, ...}, and the outer corner is filled (miter, bevel past the limit)
        -> wedge polygons.
    Returns (wedges, clips, squares)."""
    h = P["thickness"] / 2
    groups = {}
    for i, st in enumerate(strokes):
        for e in stroke_ends(st, P):
            groups.setdefault((round(e[0][0], 6), round(e[0][1], 6)), []).append((i, *e))
    wedges, clips, squares = [], {}, {}
    dot = lambda v, w: v[0] * w[0] + v[1] * w[1]
    for ends in groups.values():
        if len(ends) != 2:
            continue
        (i1, p, u1, c1, ax1), (i2, _, u2, c2, ax2) = ends
        cross = u1[0] * u2[1] - u1[1] * u2[0]
        if abs(cross) < 1e-9:  # straight continuation or same direction: nothing to fill
            continue
        if ax1 != ax2 and dot(u1, u2) > 0:
            diag, axis_u = (i2, u1) if ax1 else (i1, u2)
            clips.setdefault(diag, []).append((p, axis_u))
            continue
        e1 = min(c1, key=lambda c: dot((c[0] - p[0], c[1] - p[1]), u2))
        e2 = min(c2, key=lambda c: dot((c[0] - p[0], c[1] - p[1]), u1))
        if not ax1 and not ax2 and abs((e1[0] - p[0]) * (e2[1] - p[1]) - (e1[1] - p[1]) * (e2[0] - p[0])) < 1e-6:
            continue  # two diagonals whose cuts lie on one line (v on the baseline, ^): a flat tip
        # joined: diagonal ends get a square cut (grid-aligned ends and arc ends already have one)
        if not ax1:
            squares.setdefault(i1, set()).add(p)
            c1 = (add(p, (-u1[1] * h, u1[0] * h)), add(p, (u1[1] * h, -u1[0] * h)))
        if not ax2:
            squares.setdefault(i2, set()).add(p)
            c2 = (add(p, (-u2[1] * h, u2[0] * h)), add(p, (u2[1] * h, -u2[0] * h)))
        e1 = min(c1, key=lambda c: dot((c[0] - p[0], c[1] - p[1]), u2))
        e2 = min(c2, key=lambda c: dot((c[0] - p[0], c[1] - p[1]), u1))
        dd = (e2[0] - e1[0], e2[1] - e1[1])
        det = -cross
        t = (-dd[0] * u2[1] + u2[0] * dd[1]) / det
        s_ = (u1[0] * dd[1] - u1[1] * dd[0]) / det
        m = add(e1, u1, t)
        if t > 1e-9 or s_ > 1e-9 or math.dist(m, p) > MITER_LIMIT * h:
            pts = [p, e1, e2]
        else:
            pts = [p, e1, m, e2]
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))
        if abs(area) > 1e-6:
            wedges.append(pts)
    return wedges, clips, squares


def line_polygon(a, b, h, square=()):
    """A straight stroke's outline: flat ends cut along the grid, except ends listed in square
    (points), which are cut square to the stroke. All in font units."""
    o = flat_end_offset(a, b, h)
    L = math.dist(a, b)
    n = (-(b[1] - a[1]) / L * h, (b[0] - a[0]) / L * h)
    if n[0] * o[0] + n[1] * o[1] < 0:
        n = (-n[0], -n[1])
    sq = lambda q: any(math.dist(q, s) < 1e-6 for s in square)
    oa = n if sq(a) else o
    ob = n if sq(b) else o
    return [add(a, oa), add(b, ob), add(b, ob, -1), add(a, oa, -1)]


def clip_halfplane(pts, p, u):
    """Keep the part of a convex polygon where dot(x - p, u) >= 0."""
    out = []
    f = lambda q: (q[0] - p[0]) * u[0] + (q[1] - p[1]) * u[1]
    for a, b in zip(pts, pts[1:] + pts[:1]):
        fa, fb = f(a), f(b)
        if fa >= 0:
            out.append(a)
        if (fa >= 0) != (fb >= 0):
            t = fa / (fa - fb)
            out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return out


def glyph_outline(strokes, P):
    """Union of all strokes as a RecordingPen (outer contours ccw), or None if empty."""
    path = pathops.Path()
    pen = path.getPen()
    wedges, clips, squares = joints(strokes, P) if P["cap"] == "butt" else ([], {}, {})
    g, h = P["step"], P["thickness"] / 2
    for i, st in enumerate(strokes):
        if i in clips or i in squares:  # a diagonal with a trimmed or square-cut end
            a = (st["a"][0] * g, st["a"][1] * g)
            b = (st["b"][0] * g, st["b"][1] * g)
            pts = line_polygon(a, b, h, squares.get(i, ()))
            for p, u in clips.get(i, ()):
                pts = clip_halfplane(pts, p, u)
            if len(pts) >= 3:
                polygon(pts).draw(pen)
            continue
        for c in stroke_contours(st, P):
            c.draw(pen)
    for pts in wedges:
        polygon(pts).draw(pen)
    path.simplify(fix_winding=True)
    rec = RecordingPen()
    path.draw(rec)
    if not rec.value:
        return None
    ap = AreaPen()
    rec.replay(ap)
    if ap.value < 0:  # fontTools AreaPen: ccw is positive
        rev = RecordingPen()
        rec.replay(ReverseContourPen(rev))
        rec = rev
    return rec


def bounds(rec):
    bp = BoundsPen(None)
    rec.replay(bp)
    return bp.bounds


def is_mark(ch):
    return len(ch) == 1 and unicodedata.category(ch) == "Mn"


def half_round(v):
    """Nearest half grid step, ties upwards (the editor rounds the same way)."""
    return math.floor(v * 2 + 0.5 + 1e-6) / 2


def moved(st, dx, dy):
    s = dict(st)
    for k in ("a", "b", "c"):
        if k in s and isinstance(s[k], list):
            s[k] = [s[k][0] + dx, s[k][1] + dy]
    return s


class Glyphs:
    """Resolves components: strokes(ch) is the glyph's full stroke list, in grid steps."""

    def __init__(self, glyphs, P):
        self.glyphs, self.P, self.cache, self.boxes = glyphs, P, {}, {}

    def strokes(self, ch, stack=()):
        if ch in self.cache:
            return self.cache[ch]
        if ch in stack:
            raise ValueError(f"{ch!r}: components refer back to themselves")
        gl = self.glyphs.get(ch) or {}
        out, base = [], None
        for i, comp in enumerate(gl.get("components") or []):
            sub = self.strokes(comp["g"], stack + (ch,))
            if not sub:
                continue
            dx, dy = comp.get("dx"), comp.get("dy", 0)
            if dx is None:
                dx = 0
                if base is not None:
                    mb = self.box_of(sub)
                    dx = half_round((base[0] + base[2]) / 2 - (mb[0] + mb[2]) / 2)
            sub = [moved(st, dx, dy) for st in sub]
            if base is None:
                base = self.box_of(sub)
            out += sub
        out += gl.get("strokes") or []
        self.cache[ch] = out
        return out

    def box_of(self, strokes):
        """Ink bounding box in grid steps."""
        key = repr(strokes)
        if key not in self.boxes:
            rec = glyph_outline(strokes, self.P)
            g = self.P["step"]
            self.boxes[key] = tuple(v / g for v in bounds(rec)) if rec else (0, 0, 0, 0)
        return self.boxes[key]


def glyph_name(ch):
    cp = ord(ch)
    return UV2AGL.get(cp) or (f"uni{cp:04X}" if cp <= 0xFFFF else f"u{cp:05X}")


def notdef(P):
    g = P["step"]
    w, top = P["xHeight"] * g * 0.7, P["capHeight"] * g
    T = P["thickness"]
    rec = RecordingPen()
    for (x0, y0, x1, y1), ccw in (((0, 0, w, top), True), ((T, T, w - T, top - T), False)):
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if not ccw:
            pts.reverse()
        rec.moveTo(pts[0])
        for p in pts[1:]:
            rec.lineTo(p)
        rec.closePath()
    return rec, round(w + T)


def features(marks, letters, tnum, P, g, half):
    """OpenType feature code: mark positioning for combining marks, tabular figures."""
    out = []
    if tnum:
        out.append("feature tnum {\n" + "".join(f"  sub {n} by {t};\n" for n, t in tnum.items()) + "} tnum;")
    if marks and letters:
        raise_ = (P["ascender"] - P["xHeight"]) * g  # accents over capitals / ascenders sit this much higher
        xh = P["xHeight"] * g
        cls = {}
        lines = []
        for name, (ch, (x0, y0, x1, y1)) in marks.items():
            if ch == "\u0328":  # ogonek hangs at the right foot
                c, ax = "OGONEK", x0 + half
            elif (y0 + y1) / 2 > xh / 2:
                c, ax = "TOP", (x0 + x1) / 2
            else:
                c, ax = "BOTTOM", (x0 + x1) / 2
            cls.setdefault(c, True)
            lines.append(f"markClass {name} <anchor {round(ax)} 0> @{c};")
        rules = []
        for name, (x0, y0, x1, y1) in letters.items():
            cx = round((x0 + x1) / 2)
            up = raise_ if y1 > xh + 1 else 0
            if "TOP" in cls:
                rules.append(f"  pos base {name} <anchor {cx} {round(up)}> mark @TOP;")
            if "BOTTOM" in cls:
                rules.append(f"  pos base {name} <anchor {cx} 0> mark @BOTTOM;")
            if "OGONEK" in cls:
                rules.append(f"  pos base {name} <anchor {round(x1 - half)} 0> mark @OGONEK;")
        out.append("\n".join(lines) + "\nfeature mark {\n" + "\n".join(rules) + "\n} mark;")
    return "\n".join(out)


def ps_name(s):
    return "".join(ch for ch in s if ch.isalnum() or ch == "-")[:63] or "Untitled"


def build(src="font.json", outdir="build"):
    src, outdir = Path(src), Path(outdir)
    data = json.loads(src.read_text())
    P = data["params"]
    fam = data.get("family") or "Untitled"
    upm, g, T = 1000, P["step"], P["thickness"]
    if T >= 2 * P["radius"] * g:
        raise ValueError(f"thickness {T} must be smaller than the circle diameter {2 * P['radius'] * g}")
    half = T / 2
    sp = P.get("spacing", T)  # gap between the ink of neighbouring glyphs

    outlines = {".notdef": None}
    adv = {}
    nd, adv[".notdef"] = notdef(P)
    outlines[".notdef"] = nd
    cmap = {}
    order = [".notdef", "space"]
    outlines["space"], adv["space"] = None, round(P["space"] * g)
    cmap[32] = "space"
    cmap[0xA0] = "space"  # no-break space
    warnings = []
    G = Glyphs(data["glyphs"], P)
    o_adv = None
    if "o" in data["glyphs"] and G.strokes("o"):
        ob = G.box_of(G.strokes("o"))
        o_adv = (ob[2] - ob[0]) * g + sp
    marks, letters = {}, {}  # name -> ink box after placement (font units)
    for ch in sorted(data["glyphs"], key=ord):
        if len(ch) != 1 or ch == " ":
            continue
        strokes = G.strokes(ch)
        if not strokes:
            continue
        rec = glyph_outline(strokes, P)
        if rec is None:
            warnings.append(f"{ch!r}: strokes produced no outline")
            continue
        xmin, ymin, xmax, ymax = bounds(rec)
        mark = is_mark(ch)
        # a combining mark has no width; its ink is centred half an "o" to the left of the pen
        shift = -(o_adv or 500) / 2 - (xmin + xmax) / 2 if mark else sp / 2 - xmin
        placed = RecordingPen()
        rec.replay(TransformPen(placed, (1, 0, 0, 1, shift, 0)))
        name = glyph_name(ch)
        if name in outlines:
            name = f"uni{ord(ch):04X}"
        outlines[name] = placed
        adv[name] = 0 if mark else round(xmax - xmin + sp)
        cmap[ord(ch)] = name
        order.append(name)
        box = (xmin + shift, ymin, xmax + shift, ymax)
        if mark:
            marks[name] = (ch, box)
        elif unicodedata.category(ch).startswith("L"):
            letters[name] = box
    # tabular figures: every digit centred in the widest digit's advance
    digits = [glyph_name(c) for c in "0123456789" if ord(c) in cmap]
    tnum = {}
    if len(digits) == 10:
        W = max(adv[n] for n in digits)
        for n in digits:
            t = n + ".tnum"
            pen = RecordingPen()
            outlines[n].replay(TransformPen(pen, (1, 0, 0, 1, round((W - adv[n]) / 2), 0)))
            outlines[t], adv[t] = pen, W
            order.append(t)
            tnum[n] = t
    fea = features(marks, letters, tnum, P, g, half)

    ys = [bounds(r) for r in outlines.values() if r is not None]
    ink_top = max(b[3] for b in ys)
    ink_bot = min(b[1] for b in ys)
    # line spacing leaves room for accents on capitals: the x-height-to-ascender zone once more
    # above the ascender. Taller marks (rings, circumflexes on capitals) may poke out; the
    # usWin metrics below still cover all ink so nothing gets clipped.
    zone = P["ascender"] - P["xHeight"]
    asc = round(max(P["ascender"] * g + half, (max(P["ascender"], P["capHeight"]) + zone) * g))
    desc = round(min(P["descender"] * g - half, ink_bot))
    gap = round(0.2 * (asc - desc))

    def ink_height(ch, fallback):
        name = cmap.get(ord(ch))
        return round(bounds(outlines[name])[3]) if name and outlines.get(name) else round(fallback)
    style = "Regular"
    psn = f"{ps_name(fam)}-{style}"
    names = {
        "familyName": fam,
        "styleName": style,
        "uniqueFontIdentifier": f"{psn};{data.get('version', '1.000')}",
        "fullName": f"{fam} {style}",
        "psName": psn,
        "version": f"Version {data.get('version', '1.000')}",
    }
    meta = data.get("meta") or {}  # optional: copyright, designer, url, license, licenseUrl, trademark
    for key, nid in (("copyright", "copyright"), ("trademark", "trademark"), ("designer", "designer"),
                     ("url", "vendorURL"), ("license", "licenseDescription"), ("licenseUrl", "licenseInfoURL")):
        if meta.get(key):
            names[nid] = meta[key]
    os2 = dict(
        sTypoAscender=asc, sTypoDescender=desc, sTypoLineGap=gap,
        usWinAscent=max(asc, round(ink_top)), usWinDescent=max(-desc, round(-ink_bot)),
        sxHeight=ink_height("x", P["xHeight"] * g + half),
        sCapHeight=ink_height("H", P["capHeight"] * g + half),
        version=4, fsSelection=0x40 | 0x80, achVendID="NONE", fsType=0,  # installable embedding
    )
    outdir.mkdir(parents=True, exist_ok=True)
    files = []

    for flavor in ("otf", "ttf"):
        fb = FontBuilder(upm, isTTF=(flavor == "ttf"))
        fb.setupGlyphOrder(order)
        fb.setupCharacterMap(cmap)
        metrics = {}
        if flavor == "otf":
            cs = {}
            for name in order:
                pen = T2CharStringPen(adv[name], None)
                if outlines[name] is not None:
                    outlines[name].replay(pen)
                cs[name] = pen.getCharString()
                b = bounds(outlines[name]) if outlines[name] is not None else None
                metrics[name] = (adv[name], round(b[0]) if b else 0)
            fb.setupCFF(psn, {"FullName": names["fullName"]}, cs, {})
        else:
            glyphs = {}
            for name in order:
                pen = TTGlyphPen(None)
                if outlines[name] is not None:
                    outlines[name].replay(Cu2QuPen(pen, max_err=0.5, reverse_direction=True))
                glyphs[name] = pen.glyph()
            fb.setupGlyf(glyphs)
            glyf = fb.font["glyf"]
            for name in order:
                gl = glyf[name]
                gl.recalcBounds(glyf)
                metrics[name] = (adv[name], getattr(gl, "xMin", 0) if gl.numberOfContours else 0)
        fb.setupHorizontalMetrics(metrics)
        fb.setupHorizontalHeader(ascent=asc, descent=desc, lineGap=gap)
        fb.setupNameTable(names)
        fb.setupOS2(**os2)
        fb.font["OS/2"].recalcUnicodeRanges(fb.font)
        fb.font["OS/2"].recalcCodePageRanges(fb.font)
        fb.setupPost()
        if fea:
            addOpenTypeFeaturesFromString(fb.font, fea)
        path = outdir / f"{psn}.{flavor}"
        fb.save(str(path))
        files.append(path.name)
        if flavor == "otf":
            fb.font.flavor = "woff2"
            w = outdir / f"{psn}.woff2"
            fb.font.save(str(w))
            files.append(w.name)
    return {"files": files, "glyphs": len(order) - 2, "chars": len(cmap) - 2, "warnings": warnings, "psName": psn}


if __name__ == "__main__":
    here = Path(__file__).parent
    res = build(sys.argv[1] if len(sys.argv) > 1 else here / "font.json",
                sys.argv[2] if len(sys.argv) > 2 else here / "build")
    print(json.dumps(res, indent=2))
