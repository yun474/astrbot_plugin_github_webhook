"""在 AstrBot 的实际唤醒、插件调度和默认模型分支上验证链接预览。"""

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from astrbot.api.event import AstrMessageEvent, MessageChain
from astrbot.api.message_components import At, Plain
from astrbot.core.pipeline.process_stage.stage import ProcessStage, StarRequestSubStage
from astrbot.core.pipeline.waking_check import stage as waking
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.core.star.star_handler import star_handlers_registry

URL = "https://github.com/ioisma/HORIZON.PLUGINS"


@pytest.fixture(scope="module")
def entry():
    root = Path(__file__).parents[1]
    name = "github_card_pipeline_test"
    spec = importlib.util.spec_from_file_location(
        name, root / "main.py", submodule_search_locations=[str(root)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.PluginEntry


def make_event(text, mention=False):
    msg = AstrBotMessage()
    msg.type = MessageType.GROUP_MESSAGE
    msg.message_id = "test"
    msg.sender = MessageMember("member", "成员")
    msg.self_id = "bot"
    msg.message = ([At(qq="bot")] if mention else []) + [Plain(text)]
    msg.session_id = "group"
    msg.message_str = text
    msg.raw_message = {}
    return AstrMessageEvent(
        text, msg, PlatformMetadata("qq_official", "QQ", "test"), "group"
    )


@pytest.mark.parametrize(
    "prefix,mention,case,model",
    [
        ("云云 ", False, "preview", True),
        ("", True, "preview", True),
        ("", False, "preview", False),
        ("云云 ", False, "send_error", True),
        ("云云 ", False, "parse_error", True),
        ("云云 ", False, "disabled", True),
        ("云云 ", False, "direct_send", False),
    ],
)
@pytest.mark.parametrize("style", ["图片", "Markdown"])
async def test_wake_path(
    entry, context, monkeypatch, prefix, mention, case, model, style
):
    config = {
        "admins_id": [],
        "wake_prefix": ["云云"],
        "platform_settings": {},
        "provider_settings": {"enable": True, "prompt_prefix": "", "identifier": ""},
    }
    context.get_config = lambda **kwargs: config
    ctx = SimpleNamespace(
        astrbot_config=config,
        db_helper=None,
        astrbot_config_id="default",
        plugin_manager=SimpleNamespace(context=context),
    )
    plugin = entry(
        context,
        {
            "card_style": style,
            "target_umo": ["test:GroupMessage:group"],
            "card_scope": "关闭" if case == "disabled" else "跟随推送白名单",
        },
    )
    handler = star_handlers_registry.get_handler_by_full_name(
        entry.__module__ + "_preview_github_links"
    )
    assert handler is not None

    async def direct_send(event):
        # 对照组模拟占用原事件回复，验证框架确实会略过模型。
        await event.send(MessageChain([Plain("卡片")]))

    monkeypatch.setattr(
        handler,
        "handler",
        direct_send if case == "direct_send" else plugin.preview_github_links,
    )
    monkeypatch.setattr(
        star_handlers_registry, "get_handlers_by_event_type", lambda *a, **kw: [handler]
    )
    monkeypatch.setattr(
        "astrbot.core.platform.astr_message_event.Metric.upload", AsyncMock()
    )
    if hasattr(waking, "SessionPluginManager"):

        async def allow(event, handlers):
            return handlers

        monkeypatch.setattr(
            waking.SessionPluginManager, "filter_handlers_by_session", allow
        )
    wake = waking.WakingCheckStage()
    await wake.initialize(ctx)
    stage = ProcessStage()
    stage.ctx = ctx
    stage.star_request_sub_stage = StarRequestSubStage()
    await stage.star_request_sub_stage.initialize(ctx)
    received = []

    async def record_request(event):
        received.append(event.get_message_str())
        yield

    stage.agent_sub_stage = SimpleNamespace(process=record_request)
    gate = asyncio.Event()

    async def slow_image(*args):
        await gate.wait()
        return b"image"

    async def slow_text(*args):
        await gate.wait()
        return SimpleNamespace(render=lambda *a: "## GitHub")

    plugin.cards._text_card = slow_text
    plugin.cards._image = slow_image
    if case == "send_error":
        context.send_message.side_effect = RuntimeError("发送异常")
    if case == "parse_error":

        def broken(event):
            raise ValueError("解析异常")

        plugin.cards.submit = broken

    plugin.cards.start()
    body = "看看这个 " + URL
    event = make_event(prefix + body, mention)
    try:
        await wake.process(event)
        assert event.get_extra("activated_handlers") == [handler]
        assert event.is_at_or_wake_command == bool(prefix or mention)

        async def dispatch():
            async for _ in stage.process(event):
                pass

        await asyncio.wait_for(dispatch(), 1)
        assert received == ([body] if model else [])
        assert not event.is_stopped()
        assert event._has_send_oper == (case == "direct_send")
        gate.set()
        await asyncio.wait_for(plugin.cards.queue.join(), 1)
        assert context.send_message.await_count == int(
            case in {"preview", "send_error"}
        )
        if context.send_message.await_count:
            assert context.send_message.await_args.args[0] == event.unified_msg_origin
            assert not event._has_send_oper
    finally:
        await plugin.terminate()
