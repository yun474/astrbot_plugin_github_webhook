"""Issue 通知。"""

from .markdown import compact, escape_text, link, safe_url, status


def format_issue_message(
    action: str,
    author_name: str,
    repo_name: str,
    issue_number: int,
    title: str,
    issue_url: str,
    markdown: bool = False,
    color: bool = False,
) -> str:
    title = compact(title)
    label = {
        "opened": "新建",
        "closed": "已关闭",
        "reopened": "重新打开",
        "edited": "已编辑",
        "assigned": "已指派",
        "labeled": "添加标签",
    }.get(action, action)
    if markdown:
        badge = status(label, "8961D8" if action == "closed" else "159365", color)
        return "\n\n".join(
            [
                "# 📋 GitHub Issue",
                f"> **{escape_text(repo_name)}** · Issue \\#{int(issue_number)}",
                f"{badge} · {escape_text(author_name)}",
                link(title, issue_url),
            ]
        )
    return f"📋 Issue #{issue_number} · {label}\n{repo_name} · {author_name}\n{title}\n{safe_url(issue_url)}".strip()
