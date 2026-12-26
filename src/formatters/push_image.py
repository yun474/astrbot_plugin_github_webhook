"""在本机把 Webhook 事件摘要排成一张图片，不把私仓载荷交给外部服务。"""

import re
from io import BytesIO

from PIL import Image, ImageDraw

LABELS = {
    "push": "PUSH",
    "issues": "ISSUE",
    "pull_request": "PULL REQUEST",
    "star": "STAR",
    "release": "RELEASE",
    "workflow_run": "ACTIONS",
}


def _wrap(text, font, width, limit):
    # 使用实际字宽折行，限制长分支名和异常载荷的排版开销。
    text = text[:500].strip()
    for row in range(limit):
        if not text:
            break
        if font.getlength(text) <= width:
            yield text
            break
        last = row == limit - 1
        low, high = 1, len(text)
        available = width - (font.getlength("…") if last else 0)
        while low < high:
            mid = (low + high + 1) // 2
            if font.getlength(text[:mid]) <= available:
                low = mid
            else:
                high = mid - 1
        space = text.rfind(" ", 0, low + 1)
        cut = space if space >= low * 0.7 else low
        yield text[:cut].rstrip() + ("…" if last else "")
        text = text[cut:].lstrip()


def render_push_image(event: str, message: str) -> bytes:
    # 使用 AstrBot 的本地中文字体查找策略。旧版没有该模块时由投递层回退文本。
    from astrbot.core.utils.t2i.local_strategy import FontManager

    title_font = FontManager.get_font(39, bold=True)
    body_font = FontManager.get_font(28)
    small = FontManager.get_font(23, bold=True)
    if bytes(title_font.getmask("推")) == bytes(title_font.getmask("送")):
        title_font = FontManager.get_font(39)
    if bytes(body_font.getmask("推")) == bytes(body_font.getmask("送")):
        raise OSError("未找到可显示中文的字体")
    # 原生模板首行的图标由固定事件标签取代。图片中的裸链接不可点击，省略独立链接行。
    rows = []
    for line in message[:8192].splitlines():
        line = re.sub(r"^(?:📦|📋|🔀|🚀|⭐|💫|📎|✅|❌|⏸️)\s*", "", line).strip()
        if line and not line.startswith(("http://", "https://")):
            rows.append(line)
    title = rows[0] if rows else LABELS[event]
    if event == "push" and len(rows) > 1:
        title = rows.pop(1)
    layout = []
    y = 98
    for line in _wrap(title, title_font, 896, 2):
        layout.append((50, y, line, title_font, "#142640"))
        y += 55
    y += 12
    divider = y
    y += 27
    for row in rows[1:13]:
        bullet = row.startswith("• ")
        x = 82 if bullet else 50
        for index, line in enumerate(
            _wrap(row.removeprefix("• "), body_font, 946 - x, 3)
        ):
            if bullet and index == 0:
                layout.append((50, y, "•", body_font, "#2371d9"))
            layout.append((x, y, line, body_font, "#344c66"))
            y += 43
        y += 10

    image = Image.new("RGB", (996, y + 30), "#f0f5fb")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((14, 14, 981, y + 15), radius=28, fill="white")
    draw.rounded_rectangle((50, 52, 60, 78), radius=5, fill="#2371d9")
    draw.text((78, 49), "GitHub   /   " + LABELS[event], fill="#2066bd", font=small)
    draw.line((50, divider, 946, divider), fill="#e1eaf4", width=2)
    for x, top, line, font, color in layout:
        draw.text((x, top), line, fill=color, font=font)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
