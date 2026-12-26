"""以分支和提交摘要为主的推送通知。"""

from .markdown import compact, escape_text, link, safe_url, status


def format_push_message(
    author_name: str,
    repo_name: str,
    branch: str,
    commits: list,
    markdown: bool = False,
    color: bool = False,
    compare: str = "",
) -> str:
    count = len(commits)
    if markdown:
        lines = [
            "# 📦 GitHub Push",
            f"> **{escape_text(repo_name)}** · {escape_text(branch)}",
            f"**{escape_text(author_name)}** 推送了 {status(f'{count} 条提交', '2684E8', color)}",
        ]
    else:
        lines = [
            "📦 GitHub Push",
            f"{repo_name} · {branch}",
            f"{author_name} 推送了 {count} 条提交",
        ]
    items = []
    for commit in commits[:5]:
        commit_id = commit.get("id", "")[:7] or "commit"
        title = compact((commit.get("message") or "无提交说明").splitlines()[0], 96)
        url = safe_url(commit.get("url", ""))
        if markdown:
            items.append(f"- {link(commit_id, url)}  {escape_text(title)}")
        else:
            items.append(f"• {commit_id} {title}\n{url}".rstrip())
    lines.append("\n".join(items))
    if count > 5:
        lines.append(f"另有 {count - 5} 条提交未展开")
    if safe_url(compare):
        lines.append(link("查看全部变更 →", compare) if markdown else safe_url(compare))
    return ("\n\n" if markdown else "\n").join(lines)
