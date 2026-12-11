"""Generate PWA icons (seal-style monogram) into static/icons/."""
import os

from PIL import Image, ImageDraw, ImageFont

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "icons")
os.makedirs(OUT, exist_ok=True)


def make(size, path, maskable=False):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    inset = int(size * (0.14 if maskable else 0.02))
    draw.rounded_rectangle((inset, inset, size - inset, size - inset), radius=int(size * 0.18), fill=(14, 107, 92, 255))
    cx = cy = size // 2
    ring_r = int(size * (0.27 if maskable else 0.30))
    draw.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r), outline=(185, 127, 22, 255), width=max(3, size // 42))
    try:
        font = ImageFont.truetype("arialbd.ttf", int(size * 0.38))
    except OSError:
        font = ImageFont.load_default()
    draw.text((cx, cy), "S", font=font, fill=(255, 255, 255), anchor="mm")
    img.save(path)


make(192, os.path.join(OUT, "icon-192.png"))
make(512, os.path.join(OUT, "icon-512.png"))
make(512, os.path.join(OUT, "icon-maskable-512.png"), maskable=True)
make(180, os.path.join(OUT, "apple-touch-icon-180.png"))
print("icons written to", OUT)
