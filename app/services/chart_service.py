import io
import logging
from datetime import date

from PIL import Image, ImageDraw, ImageFont
import twstock

from app.services.stock_service import getStockName, resolveStockSymbol

logger = logging.getLogger(__name__)

WIDTH = 1200
HEIGHT = 720
VISIBLE_DAYS = 60
HISTORY_MONTHS = 5

UP_COLOR = "#DC2626"
DOWN_COLOR = "#16A34A"
MA5_COLOR = "#F59E0B"
MA20_COLOR = "#2563EB"
MA60_COLOR = "#7C3AED"
AXIS_COLOR = "#64748B"
GRID_COLOR = "#E2E8F0"
TEXT_COLOR = "#0F172A"


def buildCandlestickChartBytes(symbol, days=VISIBLE_DAYS):
    resolved = resolveStockSymbol(symbol)
    if not resolved:
        return buildFallbackChartBytes(symbol, "查無此代碼或名稱")

    try:
        historyRows = _fetchChartRows(resolved, days)
        if len(historyRows) < 5:
            return buildFallbackChartBytes(resolved, "K 線資料不足")
        image = _drawChart(resolved, historyRows, days)
        return _toPngBytes(image)
    except Exception:
        logger.exception("K 線資料抓取失敗：%s", resolved)
        return buildFallbackChartBytes(resolved, "圖表資料暫時無法取得")


def buildFallbackChartBytes(symbol, reason):
    image = Image.new("RGB", (WIDTH, HEIGHT), "#F8FAFC")
    draw = ImageDraw.Draw(image)
    titleFont = _font(44, bold=True)
    bodyFont = _font(28)
    smallFont = _font(22)

    _drawGradient(draw, "#F8FAFC", "#E0F2FE")
    draw.rounded_rectangle((70, 70, WIDTH - 70, HEIGHT - 70), radius=42, fill="#FFFFFF", outline="#D7E3F4", width=3)
    draw.rounded_rectangle((118, 118, 270, 270), radius=32, fill="#DBEAFE")
    draw.line((154, 220, 190, 178, 226, 198, 246, 158), fill="#2563EB", width=8)
    draw.ellipse((150, 216, 166, 232), fill="#2563EB")
    draw.ellipse((186, 174, 202, 190), fill="#2563EB")
    draw.ellipse((222, 194, 238, 210), fill="#2563EB")
    draw.ellipse((242, 154, 258, 170), fill="#2563EB")

    title = f"{symbol or '股票'} 圖表暫不可用"
    draw.text((320, 124), title, font=titleFont, fill="#0F172A")
    draw.text((320, 198), reason, font=bodyFont, fill="#334155")
    draw.text((320, 254), "仍可查看價格、技術指標與基本面欄位。", font=smallFont, fill="#64748B")

    left = 118
    top = 370
    right = WIDTH - 118
    bottom = 580
    draw.rounded_rectangle((left, top, right, bottom), radius=24, fill="#F8FAFC", outline="#E2E8F0", width=2)
    for i in range(4):
        y = top + 36 + i * 38
        draw.line((left + 38, y, right - 38, y), fill="#E2E8F0", width=2)
    for x in range(left + 80, right - 40, 98):
        draw.rounded_rectangle((x, bottom - 64, x + 28, bottom - 26), radius=5, fill="#CBD5E1")
        draw.line((x + 14, bottom - 110, x + 14, bottom - 58), fill="#94A3B8", width=3)

    draw.text((118, 624), "此圖片由系統即時產生，不會保存成檔案。", font=smallFont, fill="#94A3B8")
    return _toPngBytes(image)


def _drawChart(symbol, historyRows, days):
    rows = historyRows[-days:]
    maSeries = {
        "MA5": _movingAverage(historyRows, 5)[-len(rows):],
        "MA20": _movingAverage(historyRows, 20)[-len(rows):],
        "MA60": _movingAverage(historyRows, 60)[-len(rows):],
    }
    image = Image.new("RGB", (WIDTH, HEIGHT), "#F8FAFC")
    draw = ImageDraw.Draw(image)
    _drawGradient(draw, "#F8FAFC", "#EEF2FF")

    titleFont = _font(36, bold=True)
    smallFont = _font(22)
    labelFont = _font(20)
    microFont = _font(18)

    leftMargin = 64
    rightMargin = 104
    top = 98
    priceBottom = 466
    volumeTop = 518
    volumeBottom = 638
    plotLeft = leftMargin
    plotRight = WIDTH - rightMargin

    name = getStockName(symbol)
    last = rows[-1]
    prevClose = rows[-2].close if len(rows) >= 2 else last.close
    change = last.close - prevClose
    changePct = change / prevClose * 100 if prevClose else 0
    changeColor = UP_COLOR if change >= 0 else DOWN_COLOR

    draw.text((leftMargin, 28), f"{symbol} {name}", font=titleFont, fill=TEXT_COLOR)
    draw.text(
        (plotRight - 360, 34),
        f"收 {last.close:.2f}  {change:+.2f} ({changePct:+.2f}%)",
        font=smallFont,
        fill=changeColor,
    )
    draw.text(
        (leftMargin, 72),
        f"近 {len(rows)} 個交易日  K 線 / 成交量 / 均線輔助",
        font=microFont,
        fill="#475569",
    )
    _drawLegend(draw, plotRight - 390, 72, microFont, maSeries)

    highs = [row.high for row in rows]
    lows = [row.low for row in rows]
    volumes = [row.capacity or 0 for row in rows]
    maValues = [
        value
        for values in maSeries.values()
        for value in values
        if value is not None
    ]
    priceMin = min(lows + maValues)
    priceMax = max(highs + maValues)
    pad = max((priceMax - priceMin) * 0.08, 0.1)
    priceMin -= pad
    priceMax += pad
    maxVolume = max(volumes) or 1

    _grid(draw, plotLeft, top, plotRight, priceBottom, GRID_COLOR, rows=5)
    _grid(draw, plotLeft, volumeTop, plotRight, volumeBottom, GRID_COLOR, rows=2)
    _drawAxes(draw, plotLeft, top, plotRight, priceBottom, volumeTop, volumeBottom)

    count = len(rows)
    step = (plotRight - plotLeft) / count
    bodyWidth = max(6, min(18, step * 0.56))

    for values, color in (
        (maSeries["MA60"], MA60_COLOR),
        (maSeries["MA20"], MA20_COLOR),
        (maSeries["MA5"], MA5_COLOR),
    ):
        _drawLineSeries(draw, values, color, plotLeft, step, priceMin, priceMax, priceBottom, top)

    for index, row in enumerate(rows):
        x = plotLeft + step * index + step / 2
        color = UP_COLOR if row.close >= row.open else DOWN_COLOR
        yOpen = _scale(row.open, priceMin, priceMax, priceBottom, top)
        yClose = _scale(row.close, priceMin, priceMax, priceBottom, top)
        yHigh = _scale(row.high, priceMin, priceMax, priceBottom, top)
        yLow = _scale(row.low, priceMin, priceMax, priceBottom, top)
        draw.line((x, yHigh, x, yLow), fill=color, width=3)
        draw.rounded_rectangle(
            (x - bodyWidth / 2, min(yOpen, yClose), x + bodyWidth / 2, max(yOpen, yClose) + 1),
            radius=2,
            fill=color,
        )

        volHeight = (row.capacity or 0) / maxVolume * (volumeBottom - volumeTop)
        draw.rectangle((x - bodyWidth / 2, volumeBottom - volHeight, x + bodyWidth / 2, volumeBottom), fill=color)

    for value in _ticks(priceMin, priceMax, 5):
        y = _scale(value, priceMin, priceMax, priceBottom, top)
        draw.text((plotRight + 10, y - 12), f"{value:.1f}", font=labelFont, fill=AXIS_COLOR)

    maxVolumeLots = maxVolume / 1000
    for value in _ticks(0, maxVolumeLots, 3)[1:]:
        y = volumeBottom - value / maxVolumeLots * (volumeBottom - volumeTop)
        draw.text((plotRight + 10, y - 12), _formatVolumeLots(value), font=microFont, fill=AXIS_COLOR)

    for index in _dateTickIndexes(len(rows)):
        x = plotLeft + step * index + step / 2
        label = rows[index].date.strftime("%m/%d")
        draw.line((x, priceBottom, x, volumeBottom + 6), fill="#CBD5E1", width=1)
        draw.text((x - 28, volumeBottom + 14), label, font=labelFont, fill=AXIS_COLOR)

    draw.text((plotLeft, top - 24), "價格", font=microFont, fill=AXIS_COLOR)
    draw.text((plotLeft, volumeTop - 24), "成交量(張)", font=microFont, fill=AXIS_COLOR)
    draw.text(
        (leftMargin, 686),
        "資料來源：TWSE/TPEx via twstock。圖片即時產生，不會保存成檔案。",
        font=labelFont,
        fill="#94A3B8",
    )

    return image


def _fetchChartRows(symbol, visibleDays):
    stock = twstock.Stock(symbol)
    start = _monthStartMonthsAgo(HISTORY_MONTHS)
    data = stock.fetch_from(start.year, start.month)
    if len(data) < max(visibleDays, 31):
        data = stock.fetch_31()
    rows = [row for row in data if row.open and row.high and row.low and row.close]
    rows.sort(key=lambda row: row.date)
    return rows


def _drawGradient(draw, startHex, endHex):
    for y in range(HEIGHT):
        ratio = y / HEIGHT
        draw.line((0, y, WIDTH, y), fill=_blend(startHex, endHex, ratio))


def _grid(draw, left, top, right, bottom, color, rows=4):
    draw.rounded_rectangle((left, top, right, bottom), radius=18, outline=color, width=2)
    for i in range(1, rows + 1):
        y = top + (bottom - top) * i / (rows + 1)
        draw.line((left, y, right, y), fill=color, width=1)


def _scale(value, minValue, maxValue, bottom, top):
    return bottom - (value - minValue) / (maxValue - minValue) * (bottom - top)


def _ticks(minValue, maxValue, count):
    step = (maxValue - minValue) / max(count - 1, 1)
    return [minValue + step * i for i in range(count)]


def _movingAverage(rows, period):
    closes = [row.close for row in rows]
    values = []
    for index in range(len(closes)):
        if index + 1 < period:
            values.append(None)
            continue
        window = closes[index + 1 - period:index + 1]
        values.append(sum(window) / period)
    return values


def _drawLineSeries(draw, values, color, plotLeft, step, priceMin, priceMax, priceBottom, top):
    points = []
    for index, value in enumerate(values):
        if value is None:
            if len(points) >= 2:
                draw.line(points, fill=color, width=4, joint="curve")
            points = []
            continue
        x = plotLeft + step * index + step / 2
        y = _scale(value, priceMin, priceMax, priceBottom, top)
        points.append((x, y))
    if len(points) >= 2:
        draw.line(points, fill=color, width=4, joint="curve")


def _drawLegend(draw, x, y, font, maSeries):
    items = [
        ("MA5", MA5_COLOR, maSeries["MA5"][-1]),
        ("MA20", MA20_COLOR, maSeries["MA20"][-1]),
        ("MA60", MA60_COLOR, maSeries["MA60"][-1]),
    ]
    cursor = x
    for label, color, value in items:
        draw.rounded_rectangle((cursor, y + 4, cursor + 18, y + 14), radius=5, fill=color)
        text = f"{label} {_formatPrice(value)}"
        draw.text((cursor + 26, y - 1), text, font=font, fill="#334155")
        cursor += 122


def _drawAxes(draw, plotLeft, top, plotRight, priceBottom, volumeTop, volumeBottom):
    draw.line((plotLeft, top, plotLeft, priceBottom), fill="#CBD5E1", width=2)
    draw.line((plotRight, top, plotRight, priceBottom), fill="#CBD5E1", width=2)
    draw.line((plotLeft, priceBottom, plotRight, priceBottom), fill="#CBD5E1", width=2)
    draw.line((plotLeft, volumeBottom, plotRight, volumeBottom), fill="#CBD5E1", width=2)
    draw.line((plotRight, volumeTop, plotRight, volumeBottom), fill="#CBD5E1", width=2)


def _dateTickIndexes(count):
    if count <= 1:
        return [0]
    indexes = {0, count - 1}
    for ratio in (0.25, 0.5, 0.75):
        indexes.add(round((count - 1) * ratio))
    return sorted(indexes)


def _monthStartMonthsAgo(months):
    today = date.today()
    monthIndex = today.year * 12 + today.month - 1 - months
    year = monthIndex // 12
    month = monthIndex % 12 + 1
    return date(year, month, 1)


def _formatPrice(value):
    if value is None:
        return "—"
    return f"{value:.2f}"


def _formatVolumeLots(value):
    if value >= 10000:
        return f"{value / 10000:.1f}萬"
    return f"{value:.0f}"


def _toPngBytes(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def _blend(startHex, endHex, ratio):
    start = tuple(int(startHex[i:i + 2], 16) for i in (1, 3, 5))
    end = tuple(int(endHex[i:i + 2], 16) for i in (1, 3, 5))
    values = [int(start[i] + (end[i] - start[i]) * ratio) for i in range(3)]
    return tuple(values)


def _font(size, bold=False):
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
