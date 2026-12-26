"""版本发布和工作流运行结果。"""

from ..formatters.markdown import compact, escape_text, link, safe_url, status

FAILURES = {"failure", "timed_out", "action_required", "startup_failure"}


async def handle_release_event(data, context, markdown=False, color=False):
    if data.get("action") != "published":
        return None
    release = data["release"]
    if release.get("draft"):
        return None
    repo = data["repository"]["full_name"]
    tag = compact(release["tag_name"], 64)
    author = (release.get("author") or data.get("sender") or {}).get("login", "GitHub")
    preview = release.get("prerelease", False)
    label = "预发布" if preview else "正式发布"
    title = compact(release.get("name") or tag)
    notes = compact(release.get("body") or "", 180)
    url = safe_url(release.get("html_url"))
    if markdown:
        badge = status(label, "D78A15" if preview else "159365", color)
        lines = [
            "# 🚀 GitHub Release",
            f"> **{escape_text(repo)}** · {escape_text(tag)}",
            f"{badge} · {escape_text(author)}",
            link(title if title != tag else "查看版本 →", url),
            escape_text(notes),
        ]
    else:
        lines = [
            f"🚀 {label} · {tag}",
            f"{repo} · {author}",
            title if title != tag else "",
            notes,
            url,
        ]
    return ("\n\n" if markdown else "\n").join(filter(None, lines))


async def handle_workflow_event(data, context, markdown=False, color=False):
    if data.get("action") != "completed":
        return None
    run = data["workflow_run"]
    result = run["conclusion"]
    if not result:
        return None
    label = {
        "success": "运行成功",
        "failure": "运行失败",
        "timed_out": "运行超时",
        "action_required": "需要干预",
        "startup_failure": "启动失败",
        "cancelled": "已取消",
        "skipped": "已跳过",
        "neutral": "中性结果",
        "stale": "已过期",
    }.get(result, result)
    icon, tint = (
        ("✅", "159365")
        if result == "success"
        else (("❌", "D54A52") if result in FAILURES else ("⏸️", "78869B"))
    )
    repo = data["repository"]["full_name"]
    name = compact(
        run.get("name") or (data.get("workflow") or {}).get("name") or "Workflow", 80
    )
    title = f"{name} #{int(run['run_number'])}"
    branch = run.get("head_branch") or "未知分支"
    url = safe_url(run.get("html_url"))
    detail = compact(run.get("display_title") or "")
    if markdown:
        lines = [
            f"# {icon} GitHub Actions",
            f"> **{escape_text(repo)}** · {escape_text(branch)}",
            f"{status(label, tint, color)} · {link(title, url)}",
            escape_text(detail),
        ]
    else:
        lines = [f"{icon} {label} · {title}", f"{repo} · {branch}", detail, url]
    return ("\n\n" if markdown else "\n").join(filter(None, lines))
