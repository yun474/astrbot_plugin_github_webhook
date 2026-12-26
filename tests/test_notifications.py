"""覆盖会话白名单、事件筛选、渲染和真实 QQ 适配器。"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer
from astrbot.api import AstrBotConfig, message_components
from astrbot.api.star import Context

from src.core.config import PluginConfig
from src.core.events import button_links
from src.core.plugin import GitHubWebhookPlugin
from tests.test_qq_adapter import (
    QQOfficialPlatformAdapter,
    QQOfficialWebhookPlatformAdapter,
)
from tests.test_webhook import PUSH, post

REPO = {"full_name": "yun474/example", "html_url": "https://github.com/yun474/example"}
RELEASE = {
    "action": "published",
    "repository": REPO,
    "sender": {"login": "yun474"},
    "release": {
        "tag_name": "v0.6.0",
        "name": "新版通知",
        "prerelease": True,
        "body": "修复漏推\n[伪造](bad) $x$",
        "html_url": REPO["html_url"] + "/releases/tag/v0.6.0",
    },
}
RUN = {
    "action": "completed",
    "repository": REPO,
    "workflow_run": {
        "name": "CI",
        "head_branch": "release/dev",
        "run_number": 15,
        "conclusion": "failure",
        "display_title": "检查发布包",
        "html_url": REPO["html_url"] + "/actions/runs/15",
    },
}


def test_upgrade_and_clear(tmp_path):
    schema = json.loads(
        (Path(__file__).parents[1] / "_conf_schema.json").read_text("utf8")
    )
    assert schema["target_umo"]["_special"] == "umo"
    assert schema["target_umo"]["type"] == "list"
    assert schema["webhook_secret"]["secret"] is True
    path = tmp_path / "config.json"
    target = "qq:GroupMessage:openid"
    path.write_text(
        json.dumps({"target_umo": target, "webhook_secret": "test"}), encoding="utf8"
    )
    cfg = AstrBotConfig(str(path), schema=schema)
    assert PluginConfig(cfg).targets == (target,)
    assert json.loads(path.read_text("utf-8-sig"))["target_umo"] == [target]
    cfg["target_umo"] = []
    cfg.save_config()
    result = PluginConfig(AstrBotConfig(str(path), schema=schema))
    assert result.targets == () and result.webhook_secret == "test"


async def test_partial_failure_and_retry(receiver):
    plugin, client = receiver
    group = "qq:GroupMessage:abc"
    friend = "plain:FriendMessage:def"
    plugin.cfg.targets = PluginConfig({"target_umo": [group, friend, group]}).targets

    def platform(pid):
        name = "qq_official" if pid == "qq" else "aiocqhttp"
        return SimpleNamespace(meta=lambda: SimpleNamespace(name=name))

    plugin.context.get_platform_inst = platform
    calls = []

    async def send(target, chain):
        calls.append((target, chain.use_markdown_))
        if target == friend and len(calls) < 3:
            raise RuntimeError("模拟平台离线")
        return True

    plugin.context.send_message.side_effect = send
    for expected in [202, 202, 200]:
        assert (await post(client)).status == expected
        await plugin.queue.join()
    assert calls == [(group, True), (friend, False), (friend, False)]


async def test_each_target_uses_own_provider(receiver):
    plugin, client = receiver
    plugin.cfg.targets = ("a:FriendMessage:1", "b:FriendMessage:2")
    plugin.cfg.push_mode = "LLM 改写"
    plugin.context.get_current_chat_provider_id.side_effect = lambda target: target[0]
    plugin.context.llm_generate.return_value = SimpleNamespace(completion_text="已改写")
    assert (await post(client)).status == 202
    await plugin.queue.join()
    assert {
        call.kwargs["chat_provider_id"]
        for call in plugin.context.llm_generate.await_args_list
    } == {"a", "b"}


@pytest.mark.parametrize(
    "cls", [QQOfficialPlatformAdapter, QQOfficialWebhookPlatformAdapter]
)
@pytest.mark.parametrize("mode", ["原生文本", "Markdown 推送"])
async def test_qq_cold_start_authenticated_delivery(cls, mode, monkeypatch):
    monkeypatch.setattr("astrbot.core.platform.platform.Metric.upload", AsyncMock())
    adapter = object.__new__(cls)
    adapter.config = {"id": "qq"}
    adapter._session_last_message_id = {}
    adapter._session_scene = {}
    adapter._allow_group_proactive_send = True
    send = AsyncMock(return_value={"id": "ok"})
    adapter.client = SimpleNamespace(api=SimpleNamespace(post_group_message=send))
    ctx = object.__new__(Context)
    ctx.platform_manager = SimpleNamespace(platform_insts=[adapter])
    ctx.get_config = lambda **kwargs: {}
    plugin = GitHubWebhookPlugin(
        ctx,
        {
            "target_umo": ["qq:GroupMessage:user_openid"],
            "webhook_secret": "test-secret",
            "push_mode": mode,
        },
    )
    payload = dict(PUSH, compare=REPO["html_url"] + "/compare/abc...def")
    async with TestClient(TestServer(plugin.app)) as client:
        assert (await post(client, payload)).status == 202
        await plugin.queue.join()
        assert (await post(client, payload)).status == 200
        assert send.await_count == 1
        req = send.call_args.kwargs
        assert req["group_openid"] == "openid" and "msg_id" not in req
        if mode == "Markdown 推送":
            assert payload["compare"] in req["markdown"]["content"]
            if hasattr(message_components, "ActionRow"):
                buttons = req["keyboard"]["content"]["rows"][0]["buttons"]
                assert [b["action"]["data"] for b in buttons] == [
                    REPO["html_url"],
                    payload["compare"],
                ]
            else:
                assert "keyboard" not in req
        else:
            assert "keyboard" not in req and "markdown" not in req
        adapter._session_scene["openid"] = "channel"
        assert (await post(client, payload, delivery="channel")).status == 503
        assert adapter._session_scene["openid"] == "channel"
        assert send.await_count == 1


@pytest.mark.parametrize(
    "event,payload,label",
    [
        ("release", RELEASE, "预发布"),
        ("workflow_run", RUN, "运行失败"),
        (
            "release",
            dict(RELEASE, release=dict(RELEASE["release"], prerelease=False)),
            "正式发布",
        ),
        (
            "workflow_run",
            dict(RUN, workflow_run=dict(RUN["workflow_run"], conclusion="success")),
            "运行成功",
        ),
    ],
)
@pytest.mark.parametrize("mode", ["原生文本", "Markdown 推送"])
async def test_new_events(receiver, event, payload, label, mode):
    plugin, client = receiver
    plugin.cfg.push_mode = mode
    plugin.cfg.color_status = True
    assert (await post(client, payload, event=event)).status == 202
    await plugin.queue.join()
    chain = plugin.context.send_message.call_args.args[1]
    text = chain.get_plain_text()
    assert label in text and REPO["html_url"] in text
    if mode == "Markdown 推送":
        assert r"$\color{#" in text
        if event == "release":
            assert r"\[伪造\]\(bad\) \$x\$" in text
    else:
        assert r"\color" not in text and "**" not in text


@pytest.mark.parametrize(
    "event,payload",
    [
        ("push", PUSH),
        ("push", dict(PUSH, ref="refs/tags/v1")),
        ("workflow_run", dict(RUN, action="in_progress")),
        (
            "workflow_run",
            dict(RUN, workflow_run=dict(RUN["workflow_run"], conclusion="success")),
        ),
        ("release", dict(RELEASE, action="created")),
        ("release", dict(RELEASE, release=dict(RELEASE["release"], draft=True))),
        ("pull_request", {"pull_request": {"base": {"ref": "main"}}}),
    ],
)
async def test_filters_do_not_consume_quota(receiver, event, payload):
    plugin, client = receiver
    plugin.cfg.branches = ["release/*"]
    plugin.cfg.actions_failures_only = True
    assert (await post(client, payload, event=event)).status == 204
    plugin.cfg.events = []
    assert (await post(client, RUN, event="workflow_run")).status == 204
    assert plugin.rate_limiter.get_usage()[0] == 0
    plugin.context.send_message.assert_not_called()


async def test_fallback_without_buttons(receiver):
    plugin, client = receiver
    plugin.cfg.branches = ["release/*"]
    plugin.cfg.show_buttons = False
    assert (await post(client, RUN, event="workflow_run")).status == 202
    await plugin.queue.join()
    chain = plugin.context.send_message.call_args.args[1]
    assert len(chain.chain) == 1 and "运行失败" in chain.get_plain_text()


def test_buttons_stay_on_github():
    assert button_links("push", dict(PUSH, compare="https://other.example/url")) == (
        ("查看仓库", REPO["html_url"]),
    )


@pytest.mark.parametrize("mode", ["原生文本", "LLM 改写"])
async def test_only_config_can_add_mentions(receiver, mode):
    plugin, client = receiver
    plugin.cfg.push_mode = mode
    plugin.cfg.qq_mention_openid = "member"
    text = '<qqbot-at-everyone /> <qqbot-at-user id="spam" />'
    plugin.context.llm_generate.return_value = SimpleNamespace(completion_text=text)
    assert (await post(client, dict(PUSH, commits=[{"message": text}]))).status == 202
    await plugin.queue.join()
    result = plugin.context.send_message.call_args.args[1].get_plain_text()
    assert "<qqbot-at-everyone" not in result
    assert '<qqbot-at-user id="spam"' not in result
    assert result.count('<qqbot-at-user id="member"') == int(mode == "LLM 改写")


async def test_unconfirmed_channel_does_not_block_redelivery(receiver):
    plugin, client = receiver
    plugin.cfg.targets = ("qq:GroupMessage:123456",)
    scenes = {}
    platform = SimpleNamespace(
        meta=lambda: SimpleNamespace(name="qq_official"),
        _session_scene=scenes,
        _allow_group_proactive_send=True,
        remember_session_scene=lambda k, v: scenes.update({k: v}),
    )
    plugin.context.get_platform_inst = lambda _: platform
    assert (await post(client)).status == 503
    assert not plugin.completed_deliveries and not scenes
    scenes["123456"] = "group"
    assert (await post(client)).status == 202
    await plugin.queue.join()
    plugin.context.send_message.assert_awaited_once()
