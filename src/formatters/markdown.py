"""处理 GitHub 字段和 QQ Markdown 的样式。"""

import re
from urllib.parse import quote, urlsplit


def escape_text(value: str) -> str:
    text = " ".join(str(value or "").split())
    return re.sub(r"([\\\x60*_{}\[\]()#+\-.!|>~<$])", r"\\\1", text)


def safe_url(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 1024:
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            return ""
        if parsed.username is not None or any(c.isspace() for c in parsed.netloc):
            return ""
    except ValueError:
        return ""
    return quote(value, safe=":/?&=#%+@,;~-._")


def link(label: str, url: str) -> str:
    label = escape_text(label)
    url = safe_url(url)
    return f"[{label}]({url})" if url else label


def status(text: str, color: str, enabled: bool) -> str:
    # 公式只接收模板定义的固定文案或计数，外部字段始终走普通转义。
    if enabled and re.fullmatch(r"[\u4e00-\u9fff0-9 ]+", text):
        return rf"$\color{{#{color}}}{{\text{{{text}}}}}$"
    return f"**{escape_text(text)}**"


def compact(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
