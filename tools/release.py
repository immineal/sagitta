#!/usr/bin/env python3
"""Make a release of the font: name it, build it at a release version, and package it.

    .venv/bin/python tools/release.py --family "Name" [--version 1.000] [--url https://github.com/user/repo]
                                      [--about "One line about the name, kept in font.json"]

Writes the family, version and licence metadata into font.json, then fills dist/<Name>-<version>/ with
fonts/otf, fonts/ttf, fonts/webfonts (woff2), OFL.txt, README.md (from tools/release_assets/README.md),
docs/ (README pictures), specimen.png, and zips it; plus <Name>-<version>-fontsites.zip with only the
file types font sites accept.
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402

SAMPLES = [
    ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 64),
    ("abcdefghijklmnopqrstuvwxyz", 64),
    ("ÀÁÂÃÄÅĀĂĄÆÇĆČĎĐÉÊËĚĘĞĢÍÎİĶĹĽŁÑŇŐÖŒØŘŚŠŞȘŤŢÚŮŰÜŸŽŻÞẞ", 52),
    ("àáâãäåāăąæçćčďđéêëěęğģíîıķĺľłñňőöœøřśšşșťţúůűüÿžżþßð", 52),
    ("0123456789 .,:;!?¡¿-–—„“”‚‘’«»‹›'\"()[]{}/\\&@#%+−×÷*=<>_|~$€£¥¢^`°§¶©®™•…", 52),
]
PANGRAM_DE = "Zwölf Boxkämpfer jagen Viktor quer über den großen Sylter Deich."
PANGRAM_EN = "The quick brown fox jumps over the lazy dog."
PANGRAM_MORE = "Příliš žluťoučký kůň úpěl ďábelské ódy. Zażółć gęślą jaźń. Voix ambiguë d’un cœur."


def specimen_png(ttf, family, path):
    from PIL import Image, ImageDraw, ImageFont
    W, pad = 2000, 70
    big = ImageFont.truetype(str(ttf), 230)
    rows = [(family, big)] + [(t, ImageFont.truetype(str(ttf), s)) for t, s in SAMPLES]
    rows += [(t, ImageFont.truetype(str(ttf), 48)) for t in (PANGRAM_DE, PANGRAM_EN, PANGRAM_MORE)]
    heights = [f.getbbox("ÄgÜ|")[3] - f.getbbox("ÄgÜ|")[1] + 50 for _, f in rows]
    img = Image.new("L", (W, sum(heights) + 2 * pad), 255)
    d, y = ImageDraw.Draw(img), pad
    for (text, f), h in zip(rows, heights):
        while d.textlength(text, font=f) > W - 2 * pad and f.size > 20:
            f = ImageFont.truetype(str(ttf), f.size - 2)
        d.text((pad, y - f.getbbox("Ä")[1]), text, font=f, fill=17)
        y += h
    img.save(path)


README = HERE / "tools" / "release_assets" / "README.md"  # template: {{family}} {{version}} {{chars}} {{ps}} {{url}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", required=True)
    ap.add_argument("--version", default="1.000")
    ap.add_argument("--url", default="")
    ap.add_argument("--year", default=str(datetime.date.today().year))
    ap.add_argument("--about", default=None)
    a = ap.parse_args()

    src = HERE / "font.json"
    data = json.loads(src.read_text())
    holder = f"The {a.family} Project Authors" + (f" ({a.url})" if a.url else "")
    data["family"], data["version"] = a.family, a.version
    if a.about is not None:
        data["about"] = a.about
    data["meta"] = {
        "copyright": f"Copyright {a.year} {holder}",
        "license": "This Font Software is licensed under the SIL Open Font License, Version 1.1. "
                   "This license is available with a FAQ at: https://openfontlicense.org",
        "licenseUrl": "https://openfontlicense.org",
        **({"url": a.url} if a.url else {}),
    }
    tmp = src.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    os.replace(tmp, src)

    ps = f"{build.ps_name(a.family)}-Regular"
    out = HERE / "dist" / f"{build.ps_name(a.family)}-{a.version}"
    shutil.rmtree(out, ignore_errors=True)
    with tempfile.TemporaryDirectory() as t:
        res = build.build(src, t)
        if res["warnings"]:
            sys.exit(f"build warnings: {res['warnings']}")
        for sub, ext in (("otf", "otf"), ("ttf", "ttf"), ("webfonts", "woff2")):
            (out / "fonts" / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy(Path(t) / f"{ps}.{ext}", out / "fonts" / sub)
    build.build(src, HERE / "build")  # keep the editor's build in step

    ofl = (HERE / "tools" / "release_assets" / "OFL-template.txt").read_text().splitlines()
    (out / "OFL.txt").write_text("\n".join([f"Copyright (c) {a.year}, {holder}."] + ofl[5:]) + "\n")
    specimen_png(out / "fonts" / "ttf" / f"{ps}.ttf", a.family, out / "specimen.png")
    readme = README.read_text()
    for k, v in {"family": a.family, "version": a.version, "chars": res["chars"], "ps": ps, "url": a.url}.items():
        readme = readme.replace("{{" + k + "}}", str(v))
    (out / "README.md").write_text(readme)
    subprocess.run([sys.executable, str(HERE / "tools" / "readme_images.py"),
                    str(out / "fonts" / "ttf" / f"{ps}.ttf"), str(out / "docs")], check=True)
    z = shutil.make_archive(str(out), "zip", out.parent, out.name)
    # font sites (1001 Free Fonts and others) accept only ttf, otf, woff, txt, pdf, png, jpg and gif in a zip
    with tempfile.TemporaryDirectory() as t:
        flat = Path(t) / out.name
        flat.mkdir()
        for f in [*out.glob("fonts/otf/*.otf"), *out.glob("fonts/ttf/*.ttf"), out / "OFL.txt", out / "specimen.png"]:
            shutil.copy(f, flat)
        shutil.copy(out / "README.md", flat / "README.txt")
        sites = shutil.make_archive(str(out) + "-fontsites", "zip", t, out.name)
    print(json.dumps({"dir": str(out), "zip": z, "fontsites_zip": sites, "glyphs": res["glyphs"]}, indent=1))


if __name__ == "__main__":
    main()
