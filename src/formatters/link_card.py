"""把 GitHub 公开元数据排成适合窄屏阅读的纯文字预览。"""

import re
from dataclasses import dataclass

from ..services.github_links import GitHubLink
from .markdown import escape_text, link, status


def _clean(value, limit=96):
    # 摘要只保留文字。图片、链接和提及标签不能由仓库内容提供。
    text = str(value or "")[:2048]
    text = re.sub(r"<[^>\n]{0,512}>", "", text)
    text = re.sub(r"!\[[^\]\n]*\]\([^\n)]*\)", "", text)
    text = re.sub(r"\[([^\]\n]*)\]\([^\n)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text, flags=re.I)
    text = " ".join(text.replace("<", "＜").replace(">", "＞").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    # 长英文尽量按单词换行截断，避免把版本号截成半个单词。
    if cut[-1].isascii() and cut.rfind(" ") >= limit * 0.65:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip() + "…"


def _join(*parts):
    return "  ·  ".join(filter(None, parts))


def _notes(body):
    # 优先选变更列表，跳过徽章、代码块、章节标题与自动生成的链接。
    changes = []
    intro = ""
    fenced = False
    for line in str(body or "")[:8192].splitlines():
        line = line.strip()
        if line.startswith(("\x60\x60\x60", "~~~")):
            fenced = not fenced
            continue
        if (
            fenced
            or not line
            or line.startswith(("#", "![", "[![", "<", "---", "**Full Changelog"))
        ):
            continue
        bullet = re.match(r"^(?:[-*+]|\d+\.)\s+", line)
        text = (
            _clean(line[bullet.end() :] if bullet else line, 90)
            .replace("**", "")
            .replace("\x60", "")
        )
        if not text:
            continue
        if bullet:
            changes.append(text)
            if len(changes) == 2:
                break
        elif not intro:
            intro = text
    return "\n".join(changes) or intro


def _description(value):
    text = _clean(value, 124)
    first = re.split(r"(?<=[。！？])\s*[/|]\s*", text, maxsplit=1)[0]
    return first or text


def _count(data, key, label):
    n = data.get(key)
    if type(n) is not int or n < 0:
        return ""
    if n == 1 and label in ("Stars", "Forks", "Issues", "PRs"):
        label = label[:-1]
    return f"{n:,} {label}"


def _diff(stats, files):
    added, removed = stats.get("additions"), stats.get("deletions")
    delta = (
        f"+{added:,}  −{removed:,}"
        if type(added) is int and type(removed) is int
        else ""
    )
    return _join(f"{files:,} 个文件" if type(files) is int else "", delta)


@dataclass(frozen=True)
class TextCard:
    heading: str
    meta: str = ""
    summary: str = ""
    stats: str = ""
    state: str = ""
    tint: str = "16845C"
    contributors: str = ""
    issues: str = ""
    pulls: str = ""

    def render(self, item: GitHubLink, markdown: bool, color: bool = False):
        if not markdown:
            return "\n".join(
                filter(
                    None,
                    [
                        _join(self.heading, self.state),
                        self.meta,
                        self.summary,
                        self.stats,
                        self.contributors,
                        "开放中  " + _join(self.issues, self.pulls)
                        if self.issues or self.pulls
                        else "",
                        item.url,
                    ],
                )
            )
        lines = ["## " + escape_text(self.heading)]
        byline = _join(
            status(self.state, self.tint, color) if self.state else "",
            escape_text(self.meta),
        )
        if byline:
            lines.append(byline)
        if self.summary:
            parts = self.summary.splitlines()
            if len(parts) > 1:
                lines.append("\n".join("- " + escape_text(part) for part in parts))
            else:
                lines.append("> " + escape_text(self.summary))
        if self.stats:
            lines.append("**" + escape_text(self.stats) + "**")
        root = "https://github.com/" + item.repo
        if item.detail:
            label = {
                "pull": "查看 PR",
                "issues": "查看讨论",
                "commit": "查看提交",
                "releases": "查看版本",
            }[item.detail.split("/")[1]]
            links = [link(item.repo, root), link(label + " ↗", item.url)]
            separator = "\n\n" if len(item.repo) > 26 else "　·　"
        else:
            if self.issues or self.pulls:
                counts = _join(
                    link(self.issues, root + "/issues") if self.issues else "",
                    link(self.pulls, root + "/pulls") if self.pulls else "",
                )
                lines.append("开放中　" + counts)
            links = [link("仓库 ↗", root), link("版本发布", root + "/releases")]
            if self.contributors:
                links.append(link(self.contributors, root + "/graphs/contributors"))
            separator = "  ·  "
        lines.append(separator.join(links))
        return "\n\n".join(lines)


def make_card(item: GitHubLink, data: dict) -> TextCard:
    """只保留展示所需字段，避免缓存原始提交补丁和长正文。"""
    owner, name = item.repo.split("/", 1)
    if not item.detail:
        license_id = (data.get("license") or {}).get("spdx_id")
        meta = _join(
            owner,
            _clean(data.get("language"), 24),
            _clean(license_id, 24) if license_id != "NOASSERTION" else "",
        )
        description = _description(data.get("description"))
        if not description and data.get("fork"):
            parent = (data.get("parent") or {}).get("full_name")
            if parent:
                source, _, original = parent.partition("/")
                description = (
                    f"派生自 {_clean(source)} 的同名仓库"
                    if original.casefold() == name.casefold()
                    else "派生自 " + _clean(parent)
                )
        stats = _join(
            _count(data, "stargazers_count", "Stars"),
            _count(data, "forks_count", "Forks"),
        )
        return TextCard(
            "📦 " + name,
            meta,
            description,
            stats,
            "已归档" if data.get("archived") else "",
            "758195",
            contributors=_count(data, "contributors_count", "位贡献者"),
            issues=_count(data, "issues_open", "Issues"),
            pulls=_count(data, "pulls_open", "PRs"),
        )

    author = _clean((data.get("user") or data.get("author") or {}).get("login"), 40)
    if item.detail.startswith(("/issues/", "/pull/")):
        pr = item.detail.startswith("/pull/") or "pull_request" in data
        title = ("PR" if pr else "Issue") + " #" + item.detail.split("/")[-1]
        if data.get("merged") or (data.get("pull_request") or {}).get("merged_at"):
            state, tint = "已合并", "8656CE"
        elif data.get("state") == "closed":
            state, tint = (
                ("已解决", "8656CE")
                if data.get("state_reason") == "completed"
                else ("已关闭", "BE4653")
            )
        elif data.get("draft"):
            state, tint = "草稿", "758195"
        else:
            state, tint = ("待合并" if pr else "开放中"), "16845C"
        comments = _count(data, "comments", "条评论")
        base = _clean((data.get("base") or {}).get("ref"), 28)
        meta = _join(author, "目标 " + base if base else "")
        stats = _diff(data, data.get("changed_files")) if pr else ""
        return TextCard(
            ("🔀 " if pr else "💬 ") + title,
            meta,
            _clean(data.get("title"), 124),
            stats or comments,
            state,
            tint,
        )

    if item.detail.startswith("/commit/"):
        commit = data.get("commit") or {}
        person = commit.get("author") or {}
        author = author or _clean(person.get("name"), 40)
        summary = _clean((commit.get("message") or "").partition("\n")[0], 124)
        files = data.get("files")
        return TextCard(
            "🔹 " + item.title,
            _join(author, _clean(person.get("date"))[:10]),
            summary,
            _diff(
                data.get("stats") or {},
                len(files) if isinstance(files, list) and len(files) < 300 else None,
            ),
        )

    tag = item.title.removeprefix("版本 ")
    preview = data.get("prerelease")
    notes = _notes(data.get("body"))
    name = _clean(data.get("name"))
    return TextCard(
        "🚀 " + _clean(tag, 54),
        _join(author, _clean(data.get("published_at"))[:10]),
        notes or (name if name != tag else ""),
        state="预发布" if preview else "正式版",
        tint="CC8218" if preview else "16845C",
    )


def basic_card(item: GitHubLink) -> TextCard:
    """接口暂不可用时只展示能从链接确认的信息。"""
    if item.detail:
        return TextCard("GitHub · " + _clean(item.title))
    owner, name = item.repo.split("/", 1)
    return TextCard("📦 " + name, owner)
