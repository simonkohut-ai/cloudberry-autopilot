"""Draw the CloudBerry carousel as 1080x1350 JPEGs, following the CloudBerry brand guide."""
import re
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).parent
W, H, M = 1080, 1350, 96
TOP, BOTTOM = 230, H - M - 70                   # text area between the logo and the dots
INK, MUTED, PALE, PALE_MUTED = "#1e293b", "#475569", "#f8fafc", "#cbd5e1"

# ground: (headline colour, secondary colour, current dot, other dots)
THEMES = {"light": (INK, MUTED, "on", "off"),
          "dark": (PALE, PALE_MUTED, "on", "dark"),
          "amber": (INK, INK, "ink", "paleamber")}


def units(text):
    """Split into parts that stay on one line: numbers with their units, and one-letter words with the next word."""
    out, tied, words = [], False, text.split()
    for word, following in zip(words, words[1:] + [""]):
        if tied or (out and word[0] in "%‰€$£°" and out[-1][-1].isdigit()):
            out[-1] += " " + word
        else:
            out.append(word)
        bare = word.lstrip("„“\"'(")
        number = re.fullmatch(r"[+-]?\d[\d.,:/]*", bare)
        tied = bare.lower() in tuple("aikosuvz") or bool(number and bare[-1].isdigit())
        if number and bare[-1] == ".":          # "26. decembra", but not the end of a sentence
            tied = following[:1].islower()
    return out


class Type:
    def __init__(self, family, size, weight, tracking, leading):
        self.f = ImageFont.truetype(str(ROOT / "fonts" / f"{family}.ttf"), size)
        axes = [weight] if family == "SpaceGrotesk" else [min(32, max(14, size)), weight]
        self.f.set_variation_by_axes(axes)
        self.size, self.track, self.step = size, tracking * size, round(size * leading)

    def width(self, text):
        return self.f.getlength(text) + self.track * max(0, len(text) - 1)

    def wrap(self, text, width, split=False):
        lines, line = [], ""
        for word in text.split() if split else units(text):
            trial = f"{line} {word}".strip()
            if line and self.width(trial) > width:
                lines.append(line)
                line = word
            else:
                line = trial
        return lines + [line]

    def draw(self, d, x, baseline, text, color):
        if not self.track:
            return d.text((x, baseline), text, font=self.f, fill=color, anchor="ls")
        for i, ch in enumerate(text):           # letter-spacing that keeps the kerning
            at = x + self.f.getlength(text[:i + 1]) - self.f.getlength(ch) + i * self.track
            d.text((at, baseline), ch, font=self.f, fill=color, anchor="ls")


class Block:
    """Text at the largest size that fits the column and the height."""

    def __init__(self, text, family, weight, biggest, smallest, height, tracking, leading):
        for size in range(biggest, smallest - 1, -2):
            self.type = Type(family, size, weight, tracking, leading)
            self.lines = self.type.wrap(text, W - 2 * M)
            self.height = len(self.lines) * self.type.step
            if self.height <= height and max(map(self.type.width, self.lines)) <= W - 2 * M:
                break
        if max(map(self.type.width, self.lines)) > W - 2 * M:       # rather a loose break than text over the edge
            self.lines = self.type.wrap(text, W - 2 * M, split=True)
            self.height = len(self.lines) * self.type.step

    def draw(self, d, y, color):
        for i, line in enumerate(self.lines):
            self.type.draw(d, M, y + i * self.type.step + self.type.size * 0.86, line, color)
        return y + self.height


def headline(text, biggest, smallest, height):
    return Block(text, "SpaceGrotesk", 700, biggest, smallest, height, -0.02, 1.08)


def body(text, biggest, smallest, height):
    return Block(text, "Inter", 400, biggest, smallest, height, 0, 1.45)


def dots(img, theme, index, total):
    _, _, on, off = THEMES[theme]
    for i in range(total):
        dot = Image.open(ROOT / "brand" / f"dot-{on if i == index else off}.png").convert("RGBA")
        img.paste(dot, (M + i * 38, H - M - 22), dot)


def frame(theme, index, total, cover=False):
    img = Image.open(ROOT / "brand" / f"{theme}{'-cover' if cover else ''}.png").convert("RGB")
    d = ImageDraw.Draw(img)
    Type("SpaceGrotesk", 50, 600, -0.03, 1).draw(d, M + 84, 143, "cloudberry", THEMES[theme][0])
    dots(img, theme, index, total)
    return img, d


def smooth(t):
    t = min(1, max(0, t))
    return t * t * (3 - 2 * t)


def photo_cover(cfg, photo, total, text_top):
    """Full-bleed photo, navy shade behind the text, transparent white logo on top."""
    img = ImageOps.fit(photo, (W, H), Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    shade = Image.new("L", (1, H))
    for y in range(H):
        top = 0.62 - 0.32 * smooth((y - 175) / 260)
        low = smooth((y - text_top + 330) / 300)                # full strength above the text
        rest = min(1, max(0, (y - text_top) / (H - text_top)))
        shade.putpixel((0, y), round(255 * max(top, 0.76 * low + 0.16 * rest)))
    img.paste("#0f172a", (0, 0, W, H), shade.resize((W, H)))

    brand = Image.new("L", (W, H))                              # logo and name as one mask
    brand.paste(Image.open(ROOT / "brand" / "mark-white-transparent.png").getchannel("A"), (M, 88))
    Type("SpaceGrotesk", 50, 600, -0.03, 1).draw(ImageDraw.Draw(brand), M + 84, 143, "cloudberry", 255)
    img.paste("#ffffff", (0, 0, W, H), brand.point(lambda v: v * cfg["logo_opacity"]))
    dots(img, "light", 0, total)
    return img, ImageDraw.Draw(img)


def stamp(img, text):
    """Write a warning in large letters across the whole picture."""
    kind = Type("SpaceGrotesk", 150, 700, 0, 1)
    layer = Image.new("L", (1500, 260))
    kind.draw(ImageDraw.Draw(layer), (1500 - kind.width(text)) / 2, 185, text, 255)
    layer = layer.rotate(45, expand=True, resample=Image.Resampling.BICUBIC)
    at = ((W - layer.width) // 2, (H - layer.height) // 2)
    img.paste("#dc2626", (*at, at[0] + layer.width, at[1] + layer.height), layer.point(lambda v: v * 0.8))


def render(cfg, post, folder, photo=None, warning=None):
    """Save the slides as 1.jpg, 2.jpg ... With a warning, no slide is ever saved without it."""
    total = len(post["slides"]) + 2
    images = []

    # Without a photo, covers rotate white, navy, amber.
    theme = "dark" if photo else list(THEMES)[date.fromisoformat(folder.name).toordinal() % 3]
    title_c, sub_c, *_ = THEMES[theme]
    title = headline(post["cover_title"], 108, 60, 540)
    sub = body(post["cover_subtitle"], 40, 32, 120)
    y = BOTTOM - title.height - 28 - sub.height
    img, d = photo_cover(cfg, photo, total, y) if photo else frame(theme, 0, total, cover=True)
    y = title.draw(d, y, title_c)
    sub.draw(d, y + 28, sub_c)
    images.append(img)

    for i, s in enumerate(post["slides"], 1):
        img, d = frame("light", i, total)
        title = headline(s["title"], 88, 52, 390)
        text = body(s["body"], 48, 34, BOTTOM - TOP - title.height - 40)
        y = TOP + (BOTTOM - TOP - title.height - 40 - text.height) / 2
        y = title.draw(d, y, INK)
        text.draw(d, y + 40, MUTED)
        images.append(img)

    img, d = frame("dark", total - 1, total)
    title = headline(post["closing"], 92, 52, 640)
    cta = body(cfg["call_to_action"], 40, 32, 200)
    y = TOP + (BOTTOM - TOP - title.height - 40 - cta.height) / 2
    y = title.draw(d, y, PALE)
    cta.draw(d, y + 40, "#fcd34d")
    images.append(img)

    folder.mkdir(parents=True, exist_ok=True)
    for n, img in enumerate(images, 1):
        if warning:
            stamp(img, warning)
        img.save(folder / f"{n}.jpg", quality=93, subsampling=0)
    return len(images)
