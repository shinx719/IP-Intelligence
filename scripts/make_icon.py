"""Генерация иконки приложения (assets/icons/app.ico, app.png) средствами Pillow."""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "assets" / "icons"


def draw(size: int = 256) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.22, fill=(13, 17, 23, 255))
    teal = (45, 212, 191, 255)
    c = s / 2
    for r, w in ((s * 0.36, s * 0.035), (s * 0.24, s * 0.03)):
        d.ellipse([c - r, c - r, c + r, c + r], outline=teal, width=max(2, int(w)))
    d.line([c, c, c + s * 0.27, c - s * 0.23], fill=teal, width=max(2, int(s * 0.035)))
    dot = s * 0.07
    d.ellipse([c - dot, c - dot, c + dot, c + dot], fill=teal)
    red = s * 0.055
    x, y = c + s * 0.17, c + s * 0.12
    d.ellipse([x - red, y - red, x + red, y + red], fill=(239, 68, 68, 255))
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    big = draw(256)
    big.save(OUT / "app.png")
    big.save(OUT / "app.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("ok", OUT)
