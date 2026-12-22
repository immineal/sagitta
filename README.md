# Sagitta

A sagitta is the height of an arc above its chord. In this typeface every arc has the same one, because every arc has the same radius.

Sagitta is a monoline typeface made of two things: straight lines, and arcs that are a quarter, half, three-quarter or full circle. The stroke is equally thick everywhere and ends flat. That's the whole kit, and every one of the 317 characters is built from it.

[Download Sagitta 1.000](https://github.com/immineal/sagitta/releases/latest) · SIL Open Font License 1.1

## How it's built

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/construction-dark.png">
  <img alt="R, a, g, s, k and the ampersand on the step grid, with their centre lines, end points and arc centres drawn on top of the letter shapes." src="docs/construction-light.png" width="1000">
</picture>

Each glyph is stored as a skeleton of centre lines on a grid of 30-unit steps. Arcs always have a radius of 6 steps (180 units) and the stroke is 120 units wide, so a curve can't be tightened or loosened to make a letter fit. The letter has to fit the curve. Line ends are cut along the grid: steep lines get a horizontal cut, shallow ones a vertical cut.

There are only four lines to line up with. Capitals and ascenders share the top line, then come the x-height, the baseline and the descender. Where two strokes meet end to end, they're joined like one path with a mitred corner, so a stem stops where the bar starts. A diagonal that runs into a corner is trimmed, so it can't poke out past the stroke it meets.

## Languages

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/languages-dark.png">
  <img alt="A sample sentence in English, German, French, Spanish, Portuguese, Czech, Polish, Hungarian, Danish, Icelandic and Turkish." src="docs/languages-light.png" width="1000">
</picture>

The character set is Google Fonts' Latin Core, which covers most European languages. Accented letters are built from their base letter and the accent, so the accents are the same everywhere, and combining accents (U+0300 and up) are placed on any letter through the `mark` feature. Tabular figures are in `tnum`.

## Install

Get the zip from the [latest release](https://github.com/immineal/sagitta/releases/latest). On a desktop, install `fonts/otf/Sagitta-Regular.otf` (or the TTF). On the web:

```css
@font-face {
  font-family: "Sagitta";
  src: url("Sagitta-Regular.woff2") format("woff2");
}
```

## Editing the font

The glyphs live as strokes in `font.json`. `start.sh` opens a small browser editor for them, and `build.py` turns them into OTF, TTF and WOFF2. Change `a` or the acute accent and `á` follows, because it's built from both.

```sh
./start.sh                                    # editor on http://127.0.0.1:8790 (creates .venv on first run)
.venv/bin/python build.py                     # font.json -> build/*.otf, .ttf, .woff2
.venv/bin/python tools/audit.py               # flag spikes, slivers, notches and glyphs off the metric lines
.venv/bin/python tools/readme_images.py       # redraw the pictures in docs/
.venv/bin/python tools/release.py --family Sagitta --version 1.xxx --url https://github.com/immineal/sagitta
```

## Licence

Sagitta is licensed under the [SIL Open Font License 1.1](OFL.txt). You can use it in anything, embed it, change it and share it. The one catch is that the font files can't be sold on their own, and copies or changed versions have to stay under the same licence.
