"""区分拉取请求的关闭和合并。"""

from .markdown import compact, escape_text, link, safe_url, status


def format_pull_request_message(
    action: str,
    author_name: str,
    repo_name: str,
    pr_number: int,
    title: str,
    base_branch: str,
    head_branch: str,
    pr_url: str,
    markdown: bool = False,
    color: bool = False,
) -> str:
    title = compact(title)
    label = {
        "opened": "新建",
        "closed": "已关闭",
        "reopened": "重新打开",
        "synchronize": "更新提交",
        "merged": "已合并",
        "ready_for_review": "等待评审",
        "edited": "已编辑",
        "review_requested": "请求评审",
    }.get(action, action)
    if markdown:
        tint = {"merged": "8961D8", "closed": "D54A52"}.get(action, "159365")
        return "\n\n".join(
            [
                "# 🔀 GitHub Pull Request",
                f"> **{escape_text(repo_name)}** · PR \\#{int(pr_number)}",
                f"{status(label, tint, color)} · {escape_text(author_name)}",
                link(title, pr_url),
                f"{escape_text(head_branch)} → **{escape_text(base_branch)}**",
            ]
        )
    return (
        f"🔀 PR #{pr_number} · {label}\n{repo_name} · {author_name}\n{title}\n"
        f"{head_branch} → {base_branch}\n{safe_url(pr_url)}"
    ).strip()
