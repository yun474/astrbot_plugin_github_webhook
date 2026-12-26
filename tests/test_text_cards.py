"""纯文字预览不获取、上传或引用图片，也不附带键盘。"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from astrbot.api import AstrBotConfig
from astrbot.api.message_components import Plain
from astrbot.core.platform.message_session import MessageSession
from yarl import URL

from src.core.config import PluginConfig
from src.formatters.link_card import make_card
from src.services.cards import CardService
from src.services.github_links import extract_links
from tests.test_qq_adapter import (
    QQOfficialPlatformAdapter,
    QQOfficialWebhookPlatformAdapter,
)

ROOT = "https://github.com/owner/project"
TARGET = "test:GroupMessage:group-openid"


def parse(suffix=""):
    (item,) = extract_links(ROOT + suffix, 1)
    return item


def response(data=None, code=200, headers=None):
    result = AsyncMock(status=code, headers=headers or {})
    result.__aenter__.return_value = result

    async def chunks(size):
        yield json.dumps(data).encode()

    result.content = SimpleNamespace(iter_chunked=chunks)
    return SimpleNamespace(get=Mock(return_value=result))


@pytest.mark.parametrize(
    "suffix,endpoint,data,expected",
    [
        (
            "",
            "",
            {
                "description": "实用的开发工具。 / A handy dev tool",
                "license": {"spdx_id": "MIT"},
                "language": "Python",
                "stargazers_count": 12345,
                "forks_count": 0,
            },
            ["12,345 Stars", "0 Forks", "实用的开发工具。", "Python", "MIT"],
        ),
        (
            "/issues/8",
            "/issues/8",
            {
                "state": "closed",
                "state_reason": "completed",
                "title": "确认结果",
                "comments": 5,
            },
            ["已解决", "确认结果", "5 条评论"],
        ),
        (
            "/pull/23",
            "/pulls/23",
            {
                "merged": True,
                "title": "优化卡片",
                "changed_files": 2,
                "additions": 33,
                "deletions": 10,
                "base": {"ref": "main"},
            },
            ["已合并", "目标 main", "2 个文件", "33", "−10"],
        ),
        (
            "/commit/ab4512d",
            "/commits/ab4512d",
            {
                "commit": {"message": "第一行\n第二行", "author": {"name": "yun474"}},
                "stats": {"additions": 2, "deletions": 3},
            },
            ["第一行", "yun474", "ab4512d"],
        ),
        (
            "/releases/tag/rc/v1",
            "/releases/tags/rc%2Fv1",
            {
                "prerelease": True,
                "body": "# Notes\n\n升级须知\n- 修复漏推\n- 优化卡片\n- 第三项",
            },
            ["预发布", "修复漏推", "优化卡片"],
        ),
    ],
)
async def test_card_content_and_cache(context, suffix, endpoint, data, expected):
    cfg = PluginConfig({"card_style": "Markdown"})
    service = CardService(context, cfg, True)
    service._image = AsyncMock(side_effect=AssertionError)
    session = response({"id": 8, **data})
    item = parse(suffix + "?utm=hidden#abc")
    for _ in range(2):
        chain = await service._build(session, TARGET, item)
        assert (
            len(chain.chain) == 1
            and isinstance(chain.chain[0], Plain)
            and chain.use_markdown_
        )
        text = chain.get_plain_text()
        assert all(token in text for token in expected)
        assert all(
            token not in text
            for token in (
                "![",
                "githubassets",
                "hidden",
                "第二行",
                "第三项",
                "升级须知",
                "A handy",
            )
        )
        assert item.url in text
    session.get.assert_called_once()
    assert (
        session.get.call_args.args[0]
        == "https://api.github.com/repos/owner/project" + endpoint
    )
    assert not session.get.call_args.kwargs["allow_redirects"]
    service._image.assert_not_awaited()


@pytest.mark.parametrize("code", [403, 429, 500, 200])
async def test_api_unavailable_stays_text(context, code):
    service = CardService(context, PluginConfig({"card_style": "Markdown"}), True)
    session = response(code=code, headers={"Retry-After": "60"})
    if code == 200:
        session.get.side_effect = TimeoutError()
    for item in [parse(), parse("/pull/4")]:
        chain = await service._build(session, TARGET, item)
        assert chain.use_markdown_
        assert item.url in chain.get_plain_text()
        assert not any(
            s in chain.get_plain_text() for s in ("![", "0 Stars", "已合并", "待合并")
        )
    if code in (403, 429):
        session.get.assert_called_once()


@pytest.mark.parametrize("code,data", [(404, {}), (200, {"id": 42, "private": True})])
async def test_nonpublic_skipped(context, code, data):
    service = CardService(context, PluginConfig({"card_style": "Markdown"}), True)
    assert await service._build(response(data, code), TARGET, parse()) is None


@pytest.mark.parametrize(
    "parent,expected",
    [
        ("upstream/project", "派生自 upstream 的同名仓库"),
        ("upstream/old", "派生自 upstream/old"),
    ],
)
def test_fork_without_description(parent, expected):
    card = make_card(parse(), {"fork": True, "parent": {"full_name": parent}})
    assert card.summary == expected


def test_untrusted_content_cannot_embed_media():
    item = parse("/issues/4")
    data = {
        "title": "![外链](https://img.example/x) <qqbot-at-everyone /> [跳转](https://other.example) **测试**\n# 你好"
    }
    text = make_card(item, data).render(item, True)
    assert "example" not in text and "qqbot-at" not in text and "![" not in text
    assert r"\*\*测试\*\*" in text


async def test_nonnative_platform_receives_text(context):
    service = CardService(context, PluginConfig({"card_style": "Markdown"}), True)
    context.get_platform_inst = lambda _: SimpleNamespace(
        meta=lambda: SimpleNamespace(name="aiocqhttp")
    )
    chain = await service._build(
        response({"id": 1, "description": "工具箱"}), TARGET, parse()
    )
    assert not chain.use_markdown_ and isinstance(chain.chain[0], Plain)
    assert "工具箱" in chain.get_plain_text() and ROOT in chain.get_plain_text()
    assert "**" not in chain.get_plain_text()


@pytest.mark.parametrize(
    "old,new", [("图片和按钮", "图片"), ("图片", "图片"), ("Markdown", "Markdown")]
)
def test_migration(tmp_path, old, new):
    schema = json.loads(
        (Path(__file__).parents[1] / "_conf_schema.json").read_text("utf8")
    )
    assert schema["card_style"]["options"] == ["图片", "Markdown"]
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"card_style": old, "target_umo": [TARGET], "show_buttons": True}),
        encoding="utf8",
    )
    cfg = AstrBotConfig(str(path), schema=schema)
    assert PluginConfig(cfg).card_style == new
    stored = json.loads(path.read_text("utf-8-sig"))
    assert (
        stored["card_style"] == new
        and stored["show_buttons"]
        and stored["target_umo"] == [TARGET]
    )


@pytest.mark.parametrize(
    "cls", [QQOfficialPlatformAdapter, QQOfficialWebhookPlatformAdapter]
)
async def test_sdk_pure_md(context, monkeypatch, cls):
    monkeypatch.setattr("astrbot.core.platform.platform.Metric.upload", AsyncMock())
    adapter = object.__new__(cls)
    adapter.config = {"id": "test"}
    adapter._session_scene = {"group-openid": "group"}
    adapter._session_last_message_id = {}
    adapter._allow_group_proactive_send = True
    send = AsyncMock(return_value={"id": "ok"})
    adapter.client = SimpleNamespace(api=SimpleNamespace(post_group_message=send))
    service = CardService(
        context, PluginConfig({"card_style": "Markdown", "show_buttons": True}), True
    )
    chain = await service._build(
        response({"id": 1, "title": "修复漏推", "merged": True}),
        TARGET,
        parse("/pull/8"),
    )
    await adapter.send_by_session(MessageSession.from_str(TARGET), chain)
    payload = send.await_args.kwargs
    assert payload["msg_type"] == 2 and not {"keyboard", "media"} & payload.keys()
    assert "已合并" in payload["markdown"]["content"]
    assert "!" not in payload["markdown"]["content"]


def page_response(count):
    if count is None:
        return response(code=429, headers={"Retry-After": "20"}).get.return_value
    if count < 2:
        return response([{"id": 1}] * count).get.return_value
    result = response(headers={"Link": "pagination"}).get.return_value
    result.links = {
        "last": {
            "url": URL(
                f"https://api.github.com/repositories/1/list?per_page=1&page={count}"
            )
        }
    }
    return result


@pytest.mark.parametrize(
    "total,contributors,prs,expected,missing",
    [
        (
            1386,
            410,
            625,
            [
                "410 位贡献者",
                "761 Issues",
                "625 PRs",
                "/graphs/contributors",
                "/pulls)",
            ],
            ["1386 Issues"],
        ),
        (0, 2, 0, ["2 位贡献者", "0 Issues", "0 PRs"], []),
        (2, 1, 1, ["1 位贡献者", "1 Issue", "1 PR"], ["1 Issues", "1 PRs"]),
        (5, 0, 0, ["5 Issues", "0 PRs", "0 位贡献者"], []),
        (5, None, 2, ["3 Issues", "2 PRs"], ["位贡献者"]),
        (5, 2, None, ["2 位贡献者"], ["Issues", "PRs"]),
        (2, 3, 4, ["3 位贡献者", "4 PRs"], ["Issues"]),
    ],
)
async def test_repo_statistics(context, total, contributors, prs, expected, missing):
    service = CardService(context, PluginConfig({"card_style": "Markdown"}), True)
    session = response()
    session.get.side_effect = [
        response(
            {
                "id": 42,
                "open_issues_count": total,
                "stargazers_count": 88,
                "forks_count": 9,
            }
        ).get.return_value,
        page_response(contributors),
        page_response(prs),
    ]
    for _ in range(2):
        chain = await service._build(session, TARGET, parse())
        text = chain.get_plain_text()
        assert all(value in text for value in ["88 Stars", "9 Forks", *expected])
        assert all(value not in text for value in missing)
    calls = [call.args[0] for call in session.get.call_args_list]
    assert len(calls) == (3 if total else 2)
    assert calls[1].endswith("/contributors?per_page=1")
    if total:
        assert calls[2].endswith("/pulls?state=open&per_page=1")
    if None in (contributors, prs):
        assert service.api_resume > 0


async def test_count_unavailable_keeps_main_card(context):
    service = CardService(context, PluginConfig({"card_style": "Markdown"}), True)
    session = response()
    broken = response(headers={"Link": "unavailable"}).get.return_value
    broken.links = {}
    session.get.side_effect = [
        response(
            {"id": 4, "open_issues_count": 2, "description": "简介"}
        ).get.return_value,
        TimeoutError(),
        broken,
    ]
    card = await service._text_card(session, parse())
    assert (
        card.summary == "简介"
        and not card.contributors
        and not card.issues
        and not card.pulls
    )
