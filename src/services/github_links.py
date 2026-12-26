"""只用校验过的 GitHub 路径构造卡片地址。"""

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote

# 允许中文紧贴链接，排除其他域名、邮箱和 URL 中的嵌套路径。
GITHUB_PATTERN = (
    r"(?i)(?<![a-z0-9_./@:=+-])(?:https?://)?(?:www\.)?github\.com/"
    r"(?P<owner>[a-z0-9][a-z0-9-]{0,38})/(?P<repo>[a-z0-9_.-]{1,104})"
    r"(?![a-z0-9_.-])(?P<path>/[^\s?#<>，。！？、；：‘’“”【】（）,;\"']*)?"
    r"(?![a-z0-9_@:%/\\])"
)
_LINK = re.compile(GITHUB_PATTERN)
_RESERVED = {
    "orgs",
    "users",
    "settings",
    "marketplace",
    "features",
    "topics",
    "collections",
    "login",
    "signup",
    "search",
    "sponsors",
    "explore",
    "notifications",
    "apps",
}


@dataclass(frozen=True)
class GitHubLink:
    repo: str
    detail: str = ""
    title: str = "仓库"

    @property
    def url(self):
        return f"https://github.com/{self.repo}{self.detail}"

    @property
    def key(self):
        # 仓库名大小写不敏感，Release 标签保留大小写。
        return self.repo.lower() + self.detail

    def image_url(self, bucket):
        return f"https://opengraph.githubassets.com/{bucket}/{self.repo}{self.detail}"

    @property
    def api_url(self):
        path = self.detail
        if path.startswith("/pull/"):
            path = "/pulls/" + path.removeprefix("/pull/")
        elif path.startswith("/commit/"):
            path = "/commits/" + path.removeprefix("/commit/")
        elif path.startswith("/releases/tag/"):
            path = "/releases/tags/" + path.removeprefix("/releases/tag/").replace(
                "/", "%2F"
            )
        return f"https://api.github.com/repos/{self.repo}{path}"


def _parse(match):
    owner, repo, path = match.group("owner", "repo", "path")
    repo = re.sub(r"(?i)\.git$", "", repo.rstrip("."))
    if not repo or len(repo) > 100 or owner.lower() in _RESERVED or owner.endswith("-"):
        return None
    root = f"{owner}/{repo}"
    path = (path or "").rstrip(")]}！!。.,/\x60*")
    item = re.fullmatch(r"/(issues|pull)/([1-9][0-9]{0,15})(?:/.*)?", path)
    if item:
        kind, number = item.groups()
        title = "Issue" if kind == "issues" else "PR"
        return GitHubLink(root, f"/{kind}/{number}", f"{title} #{number}")
    commit = re.fullmatch(r"/commit/([a-fA-F0-9]{7,40})", path)
    if commit:
        sha = commit[1].lower()
        return GitHubLink(root, f"/commit/{sha}", f"提交 {sha[:7]}")
    if path.startswith("/releases/tag/"):
        tag = unquote(path.removeprefix("/releases/tag/"))
        if (
            not tag
            or len(tag) > 128
            or any(p in {"", ".", ".."} for p in tag.split("/"))
            or any(not c.isprintable() or c.isspace() or c in "\\?#" for c in tag)
        ):
            return None
        encoded = quote(tag, safe="/-._~")
        if len(encoded) > 600:
            return None
        return GitHubLink(root, "/releases/tag/" + encoded, "版本 " + tag)
    if path and path.split("/")[1] not in {
        "blob",
        "tree",
        "issues",
        "pulls",
        "releases",
        "actions",
        "wiki",
        "discussions",
        "compare",
        "tags",
        "commits",
    }:
        return None
    return GitHubLink(root)


def extract_links(text, limit):
    seen = set()
    for match in _LINK.finditer(text):
        item = _parse(match)
        if not item or item.key in seen:
            continue
        seen.add(item.key)
        yield item
        if len(seen) >= limit:
            return
