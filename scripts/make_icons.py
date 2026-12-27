"""生成知轨应用图标资源：Android 各密度 mipmap PNG 与 Windows .ico。

用法::

    .\\.venv\\Scripts\\python.exe scripts\\make_icons.py

生成位置：
* ``android/res/mipmap-*/ic_launcher.png``
* ``assets/zhigui.ico``
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ANDROID_RES = ROOT / "android" / "res"
ICO_OUT = ROOT / "assets" / "zhigui.ico"

BG = (31, 111, 235, 255)
FG = (255, 255, 255, 255)
GLYPH = "知"
DENSITIES = (
    ("mdpi", 48),
    ("hdpi", 72),
    ("xhdpi", 96),
    ("xxhdpi", 144),
    ("xxxhdpi", 192),
)


def load_font(size: int) -> ImageFont.ImageFont:
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc", "arialbd.ttf"):
        path = Path(r"C:\Windows\Fonts") / name
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def make_icon(size: int) -> Image.Image:
    """先按 8 倍绘制再缩小，得到平滑的圆角与字形边缘。"""
    scale = 8
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        [0, 0, big - 1, big - 1], radius=int(big * 0.24), fill=BG
    )
    font = load_font(int(big * 0.62))
    left, top, right, bottom = draw.textbbox((0, 0), GLYPH, font=font)
    draw.text(
        ((big - (right - left)) / 2 - left, (big - (bottom - top)) / 2 - top),
        GLYPH,
        font=font,
        fill=FG,
    )
    return image.resize((size, size), Image.LANCZOS)


def main() -> int:
    for density, size in DENSITIES:
        target = ANDROID_RES / f"mipmap-{density}"
        target.mkdir(parents=True, exist_ok=True)
        make_icon(size).save(target / "ic_launcher.png")
        print(f"written {target / 'ic_launcher.png'}")

    ICO_OUT.parent.mkdir(parents=True, exist_ok=True)
    make_icon(256).save(
        ICO_OUT,
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"written {ICO_OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
