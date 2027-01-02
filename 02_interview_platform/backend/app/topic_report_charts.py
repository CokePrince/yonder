"""Pure-PIL business charts and annotated component plates for topic reports."""
import io
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT_PATHS = (
    Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc",
    Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/simhei.ttf",
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
)

# Palette aligned with the platform's #1E594A dark teal theme
INK = "#172B27"
MUTED = "#526562"
PRIMARY = "#1E594A"
TEAL = "#278272"
TEAL_LIGHT = "#E6F2EE"
BG = "#FFFFFF"
CARD_BG = "#F6FAF8"
BORDER = "#D6E3DE"
RED = "#C62828"
RED_BG = "#FDECEC"
AMBER = "#B45309"
AMBER_BG = "#FEF3C7"
BLUE = "#1D4ED8"
BLUE_BG = "#DBEAFE"


def _font(size: int):
    path = next((p for p in FONT_PATHS if p.is_file()), None)
    if path:
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=max(12, size - 2))


def _bytes(image: Image.Image, fmt="PNG", **opts) -> bytes:
    buf = io.BytesIO()
    image.save(buf, fmt, **opts)
    return buf.getvalue()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    text = " ".join(str(text or "").split())
    if not text:
        return []
    lines, cur = [], ""
    for ch in text:
        test = cur + ch
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def render_horizontal_bar_chart(spec: dict) -> dict | None:
    """Render a ranked horizontal bar chart with optional right-side badge tags."""
    items = [it for it in (spec.get("items") or []) if isinstance(it, dict) and it.get("label")]
    if not items:
        return None
    items = items[:8]
    title = str(spec.get("title") or "关键发现分布")[:48]
    subtitle = str(spec.get("subtitle") or "")[:90]
    unit = str(spec.get("unit") or "场")[:8]
    max_val = max(float(spec.get("max_value") or 0), *(float(it.get("value") or 0) for it in items), 1.0)

    f_title = _font(26)
    f_sub = _font(15)
    f_label = _font(17)
    f_val = _font(16)
    f_badge = _font(14)

    W = 1040
    row_h = 62
    header_h = 92 if subtitle else 68
    H = header_h + len(items) * row_h + 36
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    draw.text((36, 24), title, font=f_title, fill=INK)
    if subtitle:
        draw.text((36, 58), subtitle, font=f_sub, fill=MUTED)
    draw.line((36, header_h - 10, W - 36, header_h - 10), fill=BORDER, width=2)

    bar_x0, bar_x1 = 300, 740
    for idx, it in enumerate(items):
        y = header_h + idx * row_h + 10
        label = str(it.get("label") or "")[:20]
        val = float(it.get("value") or 0)
        badge = str(it.get("badge") or it.get("tag") or "")[:18]
        tone = str(it.get("tone") or "primary")
        fill_color = RED if tone == "danger" else (AMBER if tone == "warn" else TEAL)

        # Label (wrap up to 2 lines)
        lines = _wrap(draw, label, f_label, bar_x0 - 52)[:2]
        for li, ln in enumerate(lines):
            draw.text((36, y + (4 if len(lines) == 1 else -4) + li * 20), ln, font=f_label, fill=INK)

        # Track + bar
        draw.rounded_rectangle((bar_x0, y + 6, bar_x1, y + 30), radius=8, fill=TEAL_LIGHT)
        if val > 0:
            fill_w = max(14, int((bar_x1 - bar_x0) * min(val / max_val, 1.0)))
            draw.rounded_rectangle((bar_x0, y + 6, bar_x0 + fill_w, y + 30), radius=8, fill=fill_color)

        val_text = f"{int(val) if val.is_integer() else round(val, 1)} {unit}".strip()
        draw.text((bar_x1 + 14, y + 8), val_text, font=f_val, fill=INK)

        if badge:
            bx = bar_x1 + 98
            bw = min(176, int(draw.textlength(badge, font=f_badge)) + 20)
            draw.rounded_rectangle((bx, y + 4, bx + bw, y + 30), radius=6, fill=CARD_BG, outline=BORDER, width=1)
            draw.text((bx + 10, y + 9), badge, font=f_badge, fill=PRIMARY)

    caption = str(spec.get("caption") or f"{title}。{subtitle}".strip("。"))
    return {"caption": caption, "alt": title, "mime": "image/png", "data": _bytes(img)}


def render_quadrant_map(spec: dict) -> dict | None:
    """Render a 2D positioning / ecosystem quadrant map."""
    points = [p for p in (spec.get("points") or []) if isinstance(p, dict) and p.get("label")]
    if len(points) < 2:
        return None
    title = str(spec.get("title") or "生态定位与需求分布图")[:48]
    subtitle = str(spec.get("subtitle") or "")[:90]
    x_label = str(spec.get("x_label") or "使用频次 / 复杂度 →")[:26]
    y_label = str(spec.get("y_label") or "痛点强度 / 价值 ↑")[:26]
    quadrants = spec.get("quadrants") or ["高价值痛点区", "核心高频区", "边缘低频区", "基础稳态区"]

    f_title, f_sub, f_axis, f_q, f_pt = _font(26), _font(15), _font(15), _font(14), _font(15)
    W, H = 1040, 620
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    draw.text((36, 22), title, font=f_title, fill=INK)
    if subtitle:
        draw.text((36, 56), subtitle, font=f_sub, fill=MUTED)

    px0, py0, px1, py1 = 84, 102, W - 46, H - 64
    mx, my = (px0 + px1) // 2, (py0 + py1) // 2

    # Subtle 4-zone tint
    draw.rectangle((px0, py0, mx, my), fill="#FBFDFC")
    draw.rectangle((mx, py0, px1, my), fill="#F2F9F6")
    draw.rectangle((px0, my, mx, py1), fill="#FAFAFA")
    draw.rectangle((mx, my, px1, py1), fill="#F8FBFA")
    draw.rectangle((px0, py0, px1, py1), outline=BORDER, width=2)
    draw.line((mx, py0, mx, py1), fill=BORDER, width=2)
    draw.line((px0, my, px1, my), fill=BORDER, width=2)

    if len(quadrants) >= 4:
        draw.text((px0 + 14, py0 + 12), str(quadrants[0])[:16], font=f_q, fill=MUTED)
        draw.text((px1 - 14, py0 + 12), str(quadrants[1])[:16], font=f_q, fill=PRIMARY, anchor="ra")
        draw.text((px0 + 14, py1 - 12), str(quadrants[2])[:16], font=f_q, fill=MUTED, anchor="ld")
        draw.text((px1 - 14, py1 - 12), str(quadrants[3])[:16], font=f_q, fill=MUTED, anchor="rd")

    draw.text((mx, py1 + 22), x_label, font=f_axis, fill=INK, anchor="mm")
    draw.text((px0, py0 - 18), y_label, font=f_axis, fill=INK, anchor="lm")

    placed = []
    coords = {}
    for p in points[:10]:
        xv = max(0.08, min(0.92, float(p.get("x", 0.5))))
        yv = max(0.08, min(0.92, float(p.get("y", 0.5))))
        cx = int(px0 + xv * (px1 - px0))
        cy = int(py1 - yv * (py1 - py0))
        tone = str(p.get("tone") or "primary")
        color = RED if tone == "danger" else (AMBER if tone == "warn" else (BLUE if tone == "info" else PRIMARY))
        r = 12
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color, outline=BG, width=3)

        lbl = str(p.get("label"))[:20]
        coords[str(p.get("label"))] = (cx, cy)
        lw = int(draw.textlength(lbl, font=f_pt)) + 16
        # Simple collision avoidance above/below point
        ly = cy - 32
        if ly < py0 + 8 or any(abs(cx - ox) < (lw + ow) // 2 and abs(ly - oy) < 28 for ox, oy, ow in placed):
            ly = cy + 20
        lx0 = max(px0 + 8, min(px1 - lw - 8, cx - lw // 2))
        draw.rounded_rectangle((lx0, ly, lx0 + lw, ly + 24), radius=6, fill=BG, outline=color, width=1)
        draw.text((lx0 + 8, ly + 4), lbl, font=f_pt, fill=INK)
        placed.append((cx, ly, lw))

    for arr in (spec.get("arrows") or [])[:4]:
        if not isinstance(arr, dict):
            continue
        p0 = coords.get(str(arr.get("from") or ""))
        p1 = coords.get(str(arr.get("to") or ""))
        if not p0 or not p1 or p0 == p1:
            continue
        draw.line((p0[0], p0[1], p1[0], p1[1]), fill=RED, width=2)
        mx_a, my_a = (p0[0] + p1[0]) // 2, (p0[1] + p1[1]) // 2
        albl = str(arr.get("label") or "")[:24]
        if albl:
            alw = int(draw.textlength(albl, font=f_q)) + 12
            draw.rounded_rectangle((mx_a - alw // 2, my_a - 11, mx_a + alw // 2, my_a + 11),
                                   radius=4, fill=RED_BG, outline=RED, width=1)
            draw.text((mx_a, my_a), albl, font=f_q, fill=RED, anchor="mm")

    caption = str(spec.get("caption") or title)
    return {"caption": caption, "alt": title, "mime": "image/png", "data": _bytes(img)}


def render_priority_matrix(spec: dict) -> dict | None:
    """Render an action priority roadmap (P0/P1/P2) with optional non-regression redlines."""
    items = [it for it in (spec.get("items") or []) if isinstance(it, dict) and it.get("title")]
    if not items:
        return None
    items = items[:6]
    redlines = [str(r)[:60] for r in (spec.get("redlines") or []) if r][:4]
    title = str(spec.get("title") or "产品改进优先级与底线约束")[:48]
    subtitle = str(spec.get("subtitle") or "")[:90]

    f_title, f_sub, f_tag, f_head, f_body = _font(26), _font(15), _font(14), _font(17), _font(14)
    W = 1040
    card_h = 84
    header_h = 92 if subtitle else 68
    redline_h = (52 + len(redlines) * 28) if redlines else 0
    H = header_h + len(items) * (card_h + 12) + redline_h + 28
    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    draw.text((36, 22), title, font=f_title, fill=INK)
    if subtitle:
        draw.text((36, 56), subtitle, font=f_sub, fill=MUTED)

    y = header_h
    for it in items:
        prio = str(it.get("priority") or "P1").upper()[:4]
        head = str(it.get("title") or "")[:34]
        detail = str(it.get("detail") or "")[:95]
        evidence = str(it.get("evidence") or "")[:24]

        if prio.startswith("P0"):
            p_bg, p_fg = RED_BG, RED
        elif prio.startswith("P1"):
            p_bg, p_fg = AMBER_BG, AMBER
        else:
            p_bg, p_fg = BLUE_BG, BLUE

        draw.rounded_rectangle((36, y, W - 36, y + card_h), radius=10, fill=CARD_BG, outline=BORDER, width=1)
        draw.rounded_rectangle((52, y + 14, 108, y + 40), radius=6, fill=p_bg)
        draw.text((80, y + 27), prio, font=f_tag, fill=p_fg, anchor="mm")
        draw.text((124, y + 15), head, font=f_head, fill=INK)
        if evidence:
            draw.text((W - 54, y + 17), evidence, font=f_tag, fill=PRIMARY, anchor="ra")
        for li, ln in enumerate(_wrap(draw, detail, f_body, W - 180)[:2]):
            draw.text((124, y + 42 + li * 19), ln, font=f_body, fill=MUTED)
        y += card_h + 12

    if redlines:
        draw.rounded_rectangle((36, y + 6, W - 36, y + redline_h - 6), radius=10, fill=RED_BG, outline="#F5B7B1", width=1)
        draw.text((52, y + 18), "不退化红线（必须保留的现有优势）", font=f_tag, fill=RED)
        for ri, rtext in enumerate(redlines):
            draw.text((56, y + 44 + ri * 26), f"• {rtext}", font=f_body, fill=INK)

    caption = str(spec.get("caption") or title)
    return {"caption": caption, "alt": title, "mime": "image/png", "data": _bytes(img)}


def render_topic_chart(spec: dict) -> dict | None:
    """Dispatch generic chart spec from LLM output to pure-PIL renderer."""
    kind = str(spec.get("type") or "").strip().lower()
    out = None
    if kind == "horizontal_bar":
        out = render_horizontal_bar_chart(spec)
    elif kind == "quadrant_map":
        out = render_quadrant_map(spec)
    elif kind == "priority_matrix":
        out = render_priority_matrix(spec)
    if out is not None and isinstance(spec.get("section_index"), int):
        out["section_index"] = spec["section_index"]
    return out


def render_annotated_image_plate(source: Path | bytes, region: dict | None, callout_text: str, caption: str) -> bytes:
    """Render an uploaded/KB interview image with region highlight and leader-line callout."""
    img_input = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else source
    with Image.open(img_input) as img_file:
        photo = ImageOps.exif_transpose(img_file).convert("RGB")
        photo.thumbnail((960, 720))

    pw, ph = photo.size
    has_callout = bool(callout_text and callout_text.strip())
    side_w = 340 if has_callout else 0
    pad = 24
    W = pw + side_w + pad * 2
    H = max(ph + pad * 2, 260)
    canvas = Image.new("RGB", (W, H), CARD_BG)
    canvas.paste(photo, (pad, pad))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((pad, pad, pad + pw, pad + ph), outline=BORDER, width=2)

    anchor_x, anchor_y = pad + int(pw * 0.55), pad + int(ph * 0.45)
    if region:
        rx = pad + region["x"] * pw
        ry = pad + region["y"] * ph
        lw = max(3, pw // 150)
        if region.get("shape") == "point":
            rad = 4 * lw
            draw.ellipse((rx - rad, ry - rad, rx + rad, ry + rad), outline=RED, width=lw)
            anchor_x, anchor_y = int(rx), int(ry)
        else:
            rw = rx + region.get("width", 0.1) * pw
            rh = ry + region.get("height", 0.1) * ph
            draw.rectangle((rx, ry, rw, rh), outline=RED, width=lw)
            anchor_x, anchor_y = int(rw), int((ry + rh) / 2)

    if has_callout:
        f_head = _font(16)
        f_body = _font(15)
        bx0 = pad + pw + 28
        bx1 = W - pad
        by0 = max(pad + 12, min(H - 160, anchor_y - 54))
        lines = _wrap(draw, callout_text.strip(), f_body, bx1 - bx0 - 24)[:6]
        by1 = by0 + 44 + len(lines) * 22
        # Leader line from region to callout box (○───[标签])
        draw.line((anchor_x, anchor_y, bx0, by0 + 28), fill=RED, width=3)
        draw.ellipse((anchor_x - 6, anchor_y - 6, anchor_x + 6, anchor_y + 6), fill=RED, outline=BG, width=2)
        draw.rounded_rectangle((bx0, by0, bx1, by1), radius=10, fill=BG, outline=RED, width=2)
        draw.text((bx0 + 12, by0 + 10), "关键标注说明", font=f_head, fill=RED)
        for li, ln in enumerate(lines):
            draw.text((bx0 + 12, by0 + 36 + li * 22), ln, font=f_body, fill=INK)

    return _bytes(canvas, "PNG")
