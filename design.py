"""Draw the CloudBerry carousel as 1080x1350 JPEGs, following the CloudBerry brand guide."""
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
W, H, M = 1080, 1350, 96
TOP, BOTTOM = 230, H - M - 70                   # text area between the logo and the dots
INK, MUTED, PALE, PALE_MUTED = "#1e293b", "#475569", "#f8fafc", "#cbd5e1"

# ground: (headline colour, secondary colour, current dot, other dots)
THEMES = {"light": (INK, MUTED, "on", "off"),
          "dark": (PALE, PALE_MUTED, "on", "dark"),
          "amber": (INK, INK, "ink", "paleamber")}


class Type:
    def __init__(self, family, size, weight, tracking, leading):
        self.f = ImageFont.truetype(str(ROOT / "fonts" / f"{family}.ttf"), size)
        axes = [weight] if family == "SpaceGrotesk" else [min(32, max(14, size)), weight]
        self.f.set_variation_by_axes(axes)
        self.size, self.track, self.step = size, tracking * size, round(size * leading)

    def width(self, text):
        return self.f.getlength(text) + self.track * max(0, len(text) - 1)

    def wrap(self, text, width):
        lines, line = [], ""
        for word in text.split():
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

    def draw(self, d, y, color):
        for i, line in enumerate(self.lines):
            self.type.draw(d, M, y + i * self.type.step + self.type.size * 0.86, line, color)
        return y + self.height


def headline(text, biggest, smallest, height):
    return Block(text, "SpaceGrotesk", 700, biggest, smallest, height, -0.02, 1.08)


def body(text, biggest, smallest, height):
    return Block(text, "Inter", 400, biggest, smallest, height, 0, 1.45)


def frame(theme, index, total, cover=False):
    title, _, on, off = THEMES[theme]
    img = Image.open(ROOT / "brand" / f"{theme}{'-cover' if cover else ''}.png").convert("RGB")
    d = ImageDraw.Draw(img)
    Type("SpaceGrotesk", 50, 600, -0.03, 1).draw(d, M + 84, 143, "cloudberry", title)
    for i in range(total):
        dot = Image.open(ROOT / "brand" / f"dot-{on if i == index else off}.png").convert("RGBA")
        img.paste(dot, (M + i * 38, H - M - 22), dot)
    return img, d


def render(cfg, post, folder):
    total = len(post["slides"]) + 2
    images = []

    # Covers rotate white, navy, amber, so the profile grid has rhythm.
    theme = list(THEMES)[date.fromisoformat(folder.name).toordinal() % 3]
    title_c, sub_c, *_ = THEMES[theme]
    img, d = frame(theme, 0, total, cover=True)
    title = headline(post["cover_title"], 108, 60, 540)
    sub = body(post["cover_subtitle"], 40, 32, 120)
    y = title.draw(d, BOTTOM - title.height - 28 - sub.height, title_c)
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
        img.save(folder / f"{n}.jpg", quality=93, subsampling=0)
    return len(images)
