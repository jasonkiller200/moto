"""產生 PWA 圖示（儀表盤風格）：python tools/make_pwa_icons.py

輸出至 app/static/icons/：
  icon-192.png / icon-512.png         一般圖示（圓角深色底）
  icon-maskable-512.png               Android 自適應圖示（滿版底色，圖形置於 80% 安全區內）
  apple-touch-icon.png (180)          iOS 主畫面圖示
  shortcut-record.png / shortcut-ai.png (96)  長按捷徑圖示
"""
import math
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "app", "static", "icons")

BG = (11, 15, 23, 255)        # #0b0f17
PANEL = (19, 26, 36, 255)     # #131a24
STEEL = (36, 50, 66, 255)     # #243242
RED = (220, 38, 38, 255)      # #dc2626
AMBER = (245, 158, 11, 255)   # #f59e0b
WHITE = (241, 245, 249, 255)  # #f1f5f9

SS = 4  # 超取樣倍率（抗鋸齒）


def _polar(cx, cy, r, deg):
    rad = math.radians(deg)
    return cx + r * math.cos(rad), cy + r * math.sin(rad)


def draw_gauge(size: int, maskable: bool = False, rounded: bool = True) -> Image.Image:
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if maskable or not rounded:
        d.rectangle([0, 0, S, S], fill=BG)
    else:
        d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=BG)

    # 圖形縮放：maskable 需落在中央 80% 安全區
    scale = 0.70 if maskable else 0.86
    cx, cy = S / 2, S / 2 + S * 0.04
    R = S * scale / 2

    # 錶盤底
    d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=PANEL, outline=STEEL, width=int(S * 0.012))

    # 刻度弧：start 135° → end 405°（順時針 270°）
    arc_r = R * 0.80
    arc_w = int(R * 0.13)
    box = [cx - arc_r, cy - arc_r, cx + arc_r, cy + arc_r]
    d.arc(box, start=135, end=330, fill=STEEL, width=arc_w)
    d.arc(box, start=330, end=360, fill=AMBER, width=arc_w)
    d.arc(box, start=360, end=405, fill=RED, width=arc_w)

    # 刻度線
    for i in range(10):
        deg = 135 + i * 30
        if deg > 405:
            break
        p1 = _polar(cx, cy, R * 0.60, deg)
        p2 = _polar(cx, cy, R * 0.68, deg)
        d.line([p1, p2], fill=WHITE, width=max(2, int(R * 0.035)))

    # 指針（指向紅區）
    needle_deg = 372
    tip = _polar(cx, cy, R * 0.74, needle_deg)
    left = _polar(cx, cy, R * 0.07, needle_deg - 90)
    right = _polar(cx, cy, R * 0.07, needle_deg + 90)
    tail = _polar(cx, cy, R * 0.16, needle_deg + 180)
    d.polygon([tip, left, tail, right], fill=RED)

    # 中心軸
    hub = R * 0.13
    d.ellipse([cx - hub, cy - hub, cx + hub, cy + hub], fill=WHITE)
    hub2 = R * 0.06
    d.ellipse([cx - hub2, cy - hub2, cx + hub2, cy + hub2], fill=BG)

    # 下方紅色飾條
    bw, bh = R * 0.70, R * 0.10
    by = cy + R * 0.52
    d.rounded_rectangle([cx - bw / 2, by, cx + bw / 2, by + bh], radius=int(bh / 2), fill=RED)

    return img.resize((size, size), Image.LANCZOS)


def draw_shortcut(size: int, kind: str) -> Image.Image:
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([0, 0, S - 1, S - 1], fill=BG)
    w = int(S * 0.09)
    c = S / 2
    if kind == "record":
        # 加號
        L = S * 0.26
        d.line([(c - L, c), (c + L, c)], fill=RED, width=w)
        d.line([(c, c - L), (c, c + L)], fill=RED, width=w)
    else:
        # AI：方形機器人臉
        bw = S * 0.46
        d.rounded_rectangle([c - bw / 2, c - bw * 0.35, c + bw / 2, c + bw * 0.45], radius=int(S * 0.06),
                            outline=AMBER, width=int(w * 0.7))
        e = S * 0.045
        for ex in (c - bw * 0.2, c + bw * 0.2):
            d.ellipse([ex - e, c - e + S * 0.03, ex + e, c + e + S * 0.03], fill=AMBER)
        d.line([(c, c - bw * 0.35), (c, c - bw * 0.6)], fill=AMBER, width=int(w * 0.6))
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    outputs = {
        "icon-192.png": draw_gauge(192),
        "icon-512.png": draw_gauge(512),
        "icon-maskable-512.png": draw_gauge(512, maskable=True),
        "apple-touch-icon.png": draw_gauge(180, rounded=False),
        "shortcut-record.png": draw_shortcut(96, "record"),
        "shortcut-ai.png": draw_shortcut(96, "ai"),
    }
    for name, im in outputs.items():
        path = os.path.join(OUT_DIR, name)
        im.save(path, "PNG", optimize=True)
        print(f"wrote {path} ({os.path.getsize(path)} bytes)")


if __name__ == "__main__":
    main()
