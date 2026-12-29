"""Draw the installer's pictures from ui/logo.svg: python scripts/build_setup_art.py (needs Pillow, only when the logo changes).

setup-back*.png is the big, tilted, faint logo behind the pages, setup-side*.png the clear one on the last page.
The -dark versions are for Windows' dark mode.
"""
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent
INK = {"": (0x2C, 0x20, 0x27), "-dark": (0xFF, 0xFF, 0xFF)}
FAINT = {"": 0.07, "-dark": 0.08}           # how much of the logo shows behind the text
TILT = 18                                    # degrees, to the left


def logo(size: int) -> Image.Image:
    """The logo as a mask, drawn four times too big so its edges come out smooth."""
    d = re.search(r' d="([^"]+)"', (HERE.parent / "ui" / "logo.svg").read_text(encoding="utf-8"))[1]
    k, big = size * 4 / 512, Image.new("1", (size * 4, size * 4))
    for shape in d.split("M")[1:]:
        points = []
        for op, nums in re.findall(r"([MLC])([^MLCZ]*)", "M" + shape):
            n = [float(x) * k for x in re.findall(r"-?[\d.]+", nums)]
            pairs = list(zip(n[::2], n[1::2]))
            if op != "C":
                points += pairs
                continue
            for i in range(0, len(pairs), 3):
                a, (b, c, e) = points[-1], pairs[i:i + 3]
                for s in range(1, 13):
                    t, u = s / 12, 1 - s / 12
                    points.append(tuple(u**3 * a[j] + 3 * u * u * t * b[j] + 3 * u * t * t * c[j] + t**3 * e[j] for j in (0, 1)))
        one = Image.new("1", big.size)
        ImageDraw.Draw(one).polygon(points, fill=1)
        big = ImageChops.logical_xor(big, one)          # a shape inside a shape is a hole
    return big.convert("L").resize((size, size), Image.LANCZOS)


def picture(name: str, size: tuple, mark: Image.Image, at: tuple, ink: tuple, strength: float = 1) -> None:
    alpha = Image.new("L", size)
    alpha.paste(mark.point(lambda v: round(v * strength)), at)
    out = Image.new("RGBA", size, ink + (0,))
    out.putalpha(alpha)
    out.save(HERE / name, optimize=True)


tilted = logo(1240).rotate(TILT, Image.BICUBIC, expand=True)
upright = logo(300)
for mode, ink in INK.items():
    picture(f"setup-back{mode}.png", (1272, 922), tilted, (1272 - tilted.width + 330, 922 - tilted.height + 400), ink, FAINT[mode])
    picture(f"setup-side{mode}.png", (430, 824), upright, (65, 250), ink)
