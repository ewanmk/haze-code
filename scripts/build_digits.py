"""Makes ui/fonts/HazeDigits-*.woff2: OpenDyslexic's digits and number signs with even room around them.

The app pulls OpenDyslexic's letters closer together, because it is a very wide font. Its digits, dots and commas have much less
room around them than its letters, so the same setting made "1.2.0" read as "120".
Only needed again if the font changes. Needs: pip install fonttools brotli
"""
from pathlib import Path

from fontTools import subset
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.t2CharStringPen import T2CharStringPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONTS = Path(__file__).resolve().parent.parent / "ui" / "fonts"
SIGNS = "0123456789.,:+-/%"
MARKS = "?!"        # also too tight, but these stay the size of the letters: app.css shows this font at 103% and the letters at 88%
SIDE = 122          # empty space on each side, in thousandths of the font size; app.css takes 120 back per letter

for style in ("Regular", "Bold"):
    font = TTFont(FONTS / f"OpenDyslexic-{style}.woff2")
    options = subset.Options(layout_features=[], name_IDs=["*"], notdef_outline=True)
    cut = subset.Subsetter(options)
    cut.populate(text=SIGNS + MARKS)
    cut.subset(font)
    top = font["CFF "].cff.topDictIndex[0]
    glyphs = font.getGlyphSet()
    marks = {font.getBestCmap()[ord(c)] for c in MARKS}
    drawn = {}
    for name in font.getGlyphOrder():
        bounds = BoundsPen(glyphs)
        glyphs[name].draw(bounds)
        left, _, right, _ = bounds.bounds or (0, 0, 0, 0)
        size = 88 / 103 if name in marks else 1
        width = round((right - left) * size) + 2 * SIDE
        pen = T2CharStringPen(width - top.Private.nominalWidthX, glyphs)       # this format stores widths relative to that
        glyphs[name].draw(TransformPen(pen, (size, 0, 0, size, SIDE - left * size, 0)))
        drawn[name] = (pen.getCharString(top.Private, top.CharStrings.globalSubrs), width, SIDE)
    for name, (shape, width, left) in drawn.items():
        top.CharStrings[name] = shape
        font["hmtx"][name] = (width, left)
    # the licence keeps the name OpenDyslexic for the original, so a changed copy needs its own
    for record in font["name"].names:
        if record.nameID in (1, 3, 4, 6, 16, 18):
            record.string = {6: f"HazeDigits-{style}", 1: "Haze Digits", 16: "Haze Digits"}.get(record.nameID, f"Haze Digits {style}")
    top.FamilyName, top.FullName = "Haze Digits", f"Haze Digits {style}"
    font["CFF "].cff.fontNames = [f"HazeDigits-{style}"]
    font.flavor = "woff2"
    out = FONTS / f"HazeDigits-{style}.woff2"
    font.save(out)
    print(out.name, out.stat().st_size, "bytes")
