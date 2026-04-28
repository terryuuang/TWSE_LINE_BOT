from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


WIDTH = 2500
HEIGHT = 1686
OUTPUT_PATH = Path("assets/rich_menu/rich_menu_main.png")
BG_TOP = "#F4F7FB"
BG_BOTTOM = "#E8EEF8"
CARD = "#FFFFFF"
CARD_ALT = "#F9FBFF"
CARD_BORDER = "#D7E3F4"
TITLE = "#122033"
SUBTITLE = "#5B6B82"
ACCENT = "#0EA5E9"
ACCENT_2 = "#2563EB"

MENU_ITEMS = [
    ("今日推薦", "盤中選股"),
    ("我的最愛", "觀察清單"),
    ("追蹤提醒", "風險監控"),
    ("查個股", "代碼 名稱"),
    ("問 AI", "即時分析"),
    ("每日摘要", "市場總覽"),
]


def main():
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (WIDTH, HEIGHT), BG_TOP)
    draw = ImageDraw.Draw(image)

    _draw_gradient(draw)
    _draw_background_shapes(draw)
    _draw_tiles(draw)

    image.save(OUTPUT_PATH, "PNG")
    print(f"saved: {OUTPUT_PATH}")


def _draw_gradient(draw):
    for y in range(HEIGHT):
        ratio = y / HEIGHT
        color = _blend(BG_TOP, BG_BOTTOM, ratio)
        draw.line([(0, y), (WIDTH, y)], fill=color)


def _draw_background_shapes(draw):
    draw.ellipse((1820, -160, 2640, 620), fill="#D8E7F9")
    draw.ellipse((-220, 1200, 720, 2060), fill="#E2ECFA")
    draw.rounded_rectangle((104, 76, 2396, 1610), radius=56, outline="#D8E2F0", width=3)


def _draw_tiles(draw):
    marginX = 150
    top = 160
    gap = 34
    tileWidth = (WIDTH - marginX * 2 - gap * 2) // 3
    tileHeight = 660
    labelFont = _load_font(88, bold=True)
    descFont = _load_font(38)
    iconFont = _load_font(132, bold=True)
    icons = ["推", "愛", "警", "查", "智", "摘"]

    for index, item in enumerate(MENU_ITEMS):
        row = index // 3
        col = index % 3
        x1 = marginX + col * (tileWidth + gap)
        y1 = top + row * (tileHeight + gap)
        x2 = x1 + tileWidth
        y2 = y1 + tileHeight

        fillColor = CARD if index % 2 == 0 else CARD_ALT
        draw.rounded_rectangle((x1, y1, x2, y2), radius=46, fill=fillColor, outline=CARD_BORDER, width=4)
        draw.rounded_rectangle((x1 + 42, y1 + 42, x1 + 228, y1 + 228), radius=32, fill=ACCENT if index < 3 else ACCENT_2)
        draw.text((x1 + 86, y1 + 58), icons[index], font=iconFont, fill="#FFFFFF")
        draw.text((x1 + 52, y1 + 312), item[0], font=labelFont, fill=TITLE)
        draw.text((x1 + 56, y1 + 430), item[1], font=descFont, fill=SUBTITLE)


def _load_font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _blend(startHex, endHex, ratio):
    start = tuple(int(startHex[i:i + 2], 16) for i in (1, 3, 5))
    end = tuple(int(endHex[i:i + 2], 16) for i in (1, 3, 5))
    values = [int(start[i] + (end[i] - start[i]) * ratio) for i in range(3)]
    return tuple(values)


if __name__ == "__main__":
    main()
