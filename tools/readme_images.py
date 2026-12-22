"""Draw the README pictures, each in a light and a dark version.

    .venv/bin/python tools/readme_images.py [font.ttf] [out_dir]

Defaults: build/<Family>-Regular.ttf and docs/. Text is set from the font's own outlines (not a text
engine), so glyphs sit exactly on the step grid in the construction drawings. The construction drawings
take their strokes from font.json.
"""
import json
import math
import sys
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

SS = 3  # supersampling
THEMES = {
    "light": dict(bg="#f4f3ef", ink="#1b1b1b", muted="#6b6860", faint="#dedbd2", tint="#d9d5cb",
                  acc="#d9480f"),
    "dark": dict(bg="#121211", ink="#ecebe5", muted="#a9a59a", faint="#2b2a27", tint="#3b3934",
                 acc="#f2703a"),
}


class Flat(BasePen):
    def __init__(self, gs):
        super().__init__(gs)
        self.polys = []

    def _moveTo(self, p):
        self.polys.append([p])

    def _lineTo(self, p):
        self.polys[-1].append(p)

    def _curveToOne(self, a, b, c):
        p0 = self.polys[-1][-1]
        for i in range(1, 17):
            t = i / 16
            u = 1 - t
            self.polys[-1].append((u**3 * p0[0] + 3 * u * u * t * a[0] + 3 * u * t * t * b[0] + t**3 * c[0],
                                   u**3 * p0[1] + 3 * u * u * t * a[1] + 3 * u * t * t * b[1] + t**3 * c[1]))

    def _closePath(self):
        pass


class Font:
    def __init__(self, path):
        self.f = TTFont(path)
        self.gs = self.f.getGlyphSet()
        self.cmap = self.f.getBestCmap()
        self.hmtx = self.f["hmtx"]
        self.upm = self.f["head"].unitsPerEm
        self._polys = {}

    def name(self, ch, tnum=False):
        n = self.cmap[ord(ch)]
        return n + ".tnum" if tnum and n + ".tnum" in self.gs else n

    def polys(self, name):
        if name not in self._polys:
            p = Flat(self.gs)
            self.gs[name].draw(p)
            self._polys[name] = p.polys
        return self._polys[name]

    def adv(self, name):
        return self.hmtx[name][0]

    def width(self, text, size, tnum=False):
        return sum(self.adv(self.name(c, tnum)) for c in text) * size / self.upm


class Canvas:
    """Colour layers drawn at SS x resolution, composited in the order they were first used."""

    def __init__(self, w, h, theme):
        self.w, self.h, self.t = w, h, THEMES[theme]
        self.layers = {}

    def layer(self, color):
        color = self.t.get(color, color)
        if color not in self.layers:
            self.layers[color] = Image.new("L", (self.w * SS, self.h * SS), 0)
        return self.layers[color]

    def draw(self, color):
        return ImageDraw.Draw(self.layer(color))

    def text(self, font, text, x, base, size, color="ink", tnum=False):
        """Set text with its baseline at y = base (pixels); returns the end x."""
        k = size / font.upm
        m = self.layer(color)
        for ch in text:
            n = font.name(ch, tnum)
            polys = font.polys(n)
            if polys:
                xs = [x + px * k for p in polys for px, _ in p]
                ys = [base - py * k for p in polys for _, py in p]
                x0, y0 = int(min(xs) * SS) - 2, int(min(ys) * SS) - 2
                x1, y1 = int(max(xs) * SS) + 3, int(max(ys) * SS) + 3
                g = Image.new("1", (x1 - x0, y1 - y0), 0)
                for p in polys:  # even-odd: holes are nested contours
                    pm = Image.new("1", g.size, 0)
                    ImageDraw.Draw(pm).polygon([((x + px * k) * SS - x0, (base - py * k) * SS - y0)
                                                for px, py in p], fill=1)
                    g = ImageChops.logical_xor(g, pm)
                m.paste(255, (x0, y0), g)
            x += font.adv(n) * k
        return x

    def line(self, a, b, color, width):
        self.draw(color).line([(a[0] * SS, a[1] * SS), (b[0] * SS, b[1] * SS)], fill=255, width=round(width * SS))

    def dot(self, p, r, color):
        self.draw(color).ellipse([(p[0] - r) * SS, (p[1] - r) * SS, (p[0] + r) * SS, (p[1] + r) * SS], fill=255)

    def ring(self, p, r, color, width):
        self.draw(color).ellipse([(p[0] - r) * SS, (p[1] - r) * SS, (p[0] + r) * SS, (p[1] + r) * SS],
                                 outline=255, width=round(width * SS))

    def arc(self, c, r, a0, a1, color, width):
        """Arc in y-down pixel space; a0, a1 in degrees counter-clockwise (y up)."""
        box = [(c[0] - r) * SS, (c[1] - r) * SS, (c[0] + r) * SS, (c[1] + r) * SS]
        self.draw(color).arc(box, -a1, -a0, fill=255, width=round(width * SS))

    def save(self, path):
        im = Image.new("RGB", (self.w, self.h), self.t["bg"])
        for color, m in self.layers.items():
            im.paste(Image.new("RGB", im.size, color), (0, 0), m.resize(im.size, Image.LANCZOS))
        im = im.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
        im.save(path, optimize=True)


W = 2000  # all pictures are 2x: shown 1000 px wide in the README




def stroke_skeleton(c, strokes, ox, base, s, r):
    """Draw the strokes' centre lines in accent: ox, base = pixel position of grid (0, 0); s = px per step."""
    P = lambda x, y: (ox + x * s, base - y * s)
    for st in strokes:
        if st["t"] == "line":
            a, b = P(*st["a"]), P(*st["b"])
            c.line(a, b, "acc", 3)
            for p in (a, b):
                c.dot(p, 6, "acc")
        else:
            cc = P(*st["c"])
            c.arc(cc, r * s, st["a"] * 90, (st["a"] + st["s"]) * 90, "acc", 3)
            c.line((cc[0] - 7, cc[1]), (cc[0] + 7, cc[1]), "acc", 2)
            c.line((cc[0], cc[1] - 7), (cc[0], cc[1] + 7), "acc", 2)
            if st["s"] < 4:
                for q in (st["a"], st["a"] + st["s"]):
                    t = math.radians(q * 90)
                    c.dot((cc[0] + r * s * math.cos(t), cc[1] - r * s * math.sin(t)), 6, "acc")


def construction(F, D, theme):
    """A few glyphs on the step grid: outline in a light tint, centre lines on top."""
    p = D["params"]
    G = build.Glyphs(D["glyphs"], p)
    chars = "Ragsk&"
    asc, xh, desc = p["ascender"], p["xHeight"], p["descender"]
    left = 340
    total = sum(F.adv(F.name(ch)) / p["step"] + 3 for ch in chars) - 3
    s = min(16, (W - 60 - left) / total)  # px per grid step
    base = 70 + asc * s
    c = Canvas(W, int(base - desc * s + 110), theme)
    for y, label in ((asc, "cap height = ascender"), (xh, "x-height"), (0, "baseline"), (desc, "descender")):
        py = base - y * s
        c.line((left - 20, py), (W - 60, py), "faint", 2)
        c.text(F, label, 60, py + 9, 26, "muted")
    x = left
    for ch in chars:
        n = F.name(ch)
        adv_steps = F.adv(n) / p["step"]
        # glyph x origin inside its advance: build.py shifts the ink to start at half the spacing
        box = build.bounds(build.glyph_outline(G.strokes(ch), p))
        ink0 = box[0] / p["step"]
        polys = F.polys(n)
        font_ink0 = min(px for q in polys for px, _ in q) / p["step"]
        ox = x + (font_ink0 - ink0) * s
        for gx in range(-2, int(adv_steps) + 3):
            for gy in range(desc, asc + 1):
                c.dot((x + gx * s, base - gy * s), 1.5, "faint")
        c.text(F, ch, x, base, s * F.upm / p["step"], "tint")
        stroke_skeleton(c, G.strokes(ch), ox, base, s, p["radius"])
        x += adv_steps * s + 3 * s
    c.text(F, f"one radius: {p['radius']} steps   ·   one stroke: {p['thickness']} units   ·   "
              f"grid step: {p['step']} units", left, c.h - 30, 30, "muted")
    return c






LANGS = [
    ("English", "The quick brown fox jumps over the lazy dog."),
    ("Deutsch", "Zwölf Boxkämpfer jagen Viktor quer über den großen Sylter Deich."),
    ("Français", "Portez ce vieux whisky au juge blond qui fume."),
    ("Español", "La cigüeña tocaba el saxofón detrás del palenque de paja."),
    ("Português", "Vovó põe açúcar no chá de tâmaras do jabuti feliz."),
    ("Čeština", "Příliš žluťoučký kůň úpěl ďábelské ódy."),
    ("Polski", "Pchnąć w tę łódź jeża lub ośm skrzyń fig."),
    ("Magyar", "Árvíztűrő tükörfúrógép."),
    ("Dansk", "Høj bly gom vandt fræk sexquiz på wc."),
    ("Íslenska", "Kæmi ný öxi hér, ykist þjófum nú bæði víl og ádrepa."),
    ("Türkçe", "Pijamalı hasta yağız şoföre çabucak güvendi."),
]


def languages(F, D, theme):
    size, lh = 50, 104
    c = Canvas(W, 60 + len(LANGS) * lh, theme)
    for i, (lang, text) in enumerate(LANGS):
        base = 100 + i * lh
        c.text(F, lang, 60, base, 28, "muted")
        sz = size
        while 320 + F.width(text, sz) > W - 60:
            sz -= 2
        c.text(F, text, 320, base, sz)
    return c







PICTURES = {"construction": construction, "languages": languages}


def main():
    D = json.loads((HERE / "font.json").read_text())
    ttf = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "build" / f"{build.ps_name(D['family'])}-Regular.ttf"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "docs"
    out.mkdir(parents=True, exist_ok=True)
    F = Font(ttf)
    D["chars"] = len(F.cmap) - 2  # as build.py counts them: without space and no-break space
    for name, fn in PICTURES.items():
        for theme in THEMES:
            fn(F, D, theme).save(out / f"{name}-{theme}.png")
    print(out)


if __name__ == "__main__":
    main()
