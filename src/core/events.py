"""事件筛选和按钮地址共用同一份 GitHub 载荷。"""

from fnmatch import fnmatchcase
from urllib.parse import urlsplit

from ..formatters.markdown import safe_url
from ..handlers.issues_handler import handle_issues_event
from ..handlers.pull_request_handler import handle_pull_request_event
from ..handlers.push_handler import handle_push_event
from ..handlers.releases import FAILURES, handle_release_event, handle_workflow_event
from ..handlers.star_handler import handle_star_event

HANDLERS = {
    "push": handle_push_event,
    "issues": handle_issues_event,
    "pull_request": handle_pull_request_event,
    "star": handle_star_event,
    "release": handle_release_event,
    "workflow_run": handle_workflow_event,
}


def matches(cfg, event, data):
    if event not in HANDLERS or event not in cfg.events:
        return False
    if event == "workflow_run":
        if data.get("action") != "completed":
            return False
        if (
            cfg.actions_failures_only
            and data["workflow_run"]["conclusion"] not in FAILURES
        ):
            return False
    if not cfg.branches:
        return True
    if event == "push":
        ref = data["ref"]
        if not ref.startswith("refs/heads/"):
            return False
        branch = ref.removeprefix("refs/heads/")
    elif event == "pull_request":
        branch = data["pull_request"]["base"]["ref"]
    elif event == "workflow_run":
        branch = data["workflow_run"].get("head_branch")
    else:
        return True
    return bool(branch) and any(fnmatchcase(branch, rule) for rule in cfg.branches)


def button_links(event, data):
    repo = data["repository"]
    root = safe_url(repo.get("html_url") or f"https://github.com/{repo['full_name']}")
    choices = [("查看仓库", root)]
    if event == "push":
        choices.append(("全部变更", safe_url(data.get("compare"))))
    elif event != "star":
        key, label = {
            "issues": ("issue", "查看 Issue"),
            "pull_request": ("pull_request", "查看 PR"),
            "release": ("release", "查看版本"),
            "workflow_run": ("workflow_run", "运行日志"),
        }[event]
        choices.append((label, safe_url(data[key].get("html_url"))))
    # 按钮仅跳转到当前 GitHub 仓库，不从 LLM 输出解析链接。
    expected = f"https://github.com/{repo['full_name']}"
    return tuple(
        (label, url)
        for label, url in choices
        if url
        and len(url) <= 1024
        and urlsplit(url).netloc == "github.com"
        and (url == expected or url.startswith(expected + "/"))
    )
