_PRIMARY = "#2563EB"
_DARK = "#111827"
_GRAY = "#64748B"
_LIGHT = "#F8FAFC"
_BORDER = "#E5E7EB"


def buildAIAnswerFlex(reply, symbol=None, title="AI 分析"):
    sections = _sections(reply)
    headerSubtitle = f"標的 {symbol}" if symbol else "台股研究助理"
    return {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box",
            "layout": "vertical",
            "backgroundColor": "#111827",
            "paddingAll": "16px",
            "contents": [
                {"type": "text", "text": title, "size": "lg", "weight": "bold", "color": "#FFFFFF"},
                {"type": "text", "text": headerSubtitle, "size": "xs", "color": "#CBD5E1", "margin": "xs"},
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "spacing": "md",
            "contents": [_sectionBox(section) for section in sections],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "12px",
            "contents": [
                {"type": "text", "text": "依目前資料估算，請搭配流動性與風險控管。", "size": "xs", "color": "#94A3B8", "wrap": True},
            ],
        },
    }


def _sections(reply):
    text = (reply or "").strip()
    if not text:
        return [{"title": "目前無回覆", "lines": ["請稍後再試。"]}]

    blocks = [block.strip() for block in text.split("\n\n") if block.strip()]
    if len(blocks) <= 1:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        blocks = _chunkLines(lines, size=3)

    sections = []
    for block in blocks[:4]:
        lines = [line.strip() for line in str(block).splitlines() if line.strip()]
        if not lines:
            continue
        title, bodyLines = _splitTitle(lines)
        sections.append({"title": title, "lines": bodyLines[:4]})

    return sections or [{"title": "分析摘要", "lines": [_clip(text, 90)]}]


def _splitTitle(lines):
    first = _cleanPrefix(lines[0])
    if len(lines) == 1:
        return "分析摘要", [_clip(first, 120)]
    if len(first) <= 18 and not first.endswith(("。", "；")):
        return first, [_clip(_cleanPrefix(line), 120) for line in lines[1:]]
    return "分析摘要", [_clip(_cleanPrefix(line), 120) for line in lines]


def _sectionBox(section):
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": _LIGHT,
        "borderColor": _BORDER,
        "borderWidth": "1px",
        "cornerRadius": "8px",
        "paddingAll": "12px",
        "spacing": "xs",
        "contents": [
            {"type": "text", "text": section["title"], "size": "sm", "weight": "bold", "color": _DARK, "wrap": True},
            *[
                {"type": "text", "text": line, "size": "xs", "color": _GRAY, "wrap": True}
                for line in section["lines"]
            ],
        ],
    }


def _chunkLines(lines, size):
    return ["\n".join(lines[index:index + size]) for index in range(0, len(lines), size)]


def _cleanPrefix(text):
    text = text.strip()
    for prefix in ("→", "-", "*"):
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    if len(text) > 2 and text[0].isdigit() and text[1] in (".", "、"):
        return text[2:].strip()
    return text


def _clip(text, limit):
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit - 1].rstrip() + "…"
