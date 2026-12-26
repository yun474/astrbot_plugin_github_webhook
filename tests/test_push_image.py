"""验证两个选择器互不影响，以及每个事件只生成一张本地图片。"""

import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from astrbot.api.message_components import Image, Plain
from astrbot.core.platform.message_session import MessageSession

from src.core.config import PluginConfig
from src.formatters.push_image import render_push_image
from tests.test_qq_adapter import (
    QQOfficialPlatformAdapter,
    QQOfficialWebhookPlatformAdapter,
)
from tests.test_webhook import post


@pytest.mark.parametrize("card", ["Markdown", "图片"])
@pytest.mark.parametrize("mode", ["Markdown 推送", "图片推送", "原生文本", "LLM 改写"])
def test_independent_modes(card, mode):
    cfg = PluginConfig({"card_style": card, "push_mode": mode})
    assert cfg.card_style == card and cfg.push_mode == mode


@pytest.mark.parametrize(
    "cls", [QQOfficialPlatformAdapter, QQOfficialWebhookPlatformAdapter]
)
async def test_picture_delivery(receiver, monkeypatch, cls):
    plugin, client = receiver
    plugin.cfg.card_style = "Markdown"
    plugin.cfg.push_mode = "图片推送"
    plugin.cfg.qq_mention_openid = "member"
    plugin.cfg.targets = (
        "test:GroupMessage:group-openid",
        "test:GroupMessage:group-other",
    )
    plugin.supports_qq_markdown = False
    monkeypatch.setattr("astrbot.core.platform.platform.Metric.upload", AsyncMock())
    adapter = object.__new__(cls)
    adapter.config = {"id": "test"}
    adapter._session_scene = {"group-openid": "group", "group-other": "group"}
    adapter._session_last_message_id = {}
    adapter._allow_group_proactive_send = True
    send = AsyncMock(return_value={"id": "sent"})
    upload = AsyncMock(
        return_value={"file_uuid": "id", "file_info": "fake", "ttl": 100}
    )
    adapter.client = SimpleNamespace(
        api=SimpleNamespace(
            post_group_message=send, _http=SimpleNamespace(request=upload)
        )
    )
    plugin.context.get_platform_inst = lambda _: adapter

    async def forward(target, chain):
        assert (
            not chain.use_markdown_
            and len(chain.chain) == 1
            and isinstance(chain.chain[0], Image)
        )
        await adapter.send_by_session(MessageSession.from_str(target), chain)
        return True

    plugin.context.send_message.side_effect = forward
    renderer = Mock(return_value=b"fake-image")
    monkeypatch.setattr("src.core.plugin.render_push_image", renderer)
    assert (await post(client)).status == 202
    await plugin.queue.join()
    renderer.assert_called_once()
    assert "修复通知" in renderer.call_args.args[1]
    assert send.await_count == 2 and upload.await_count == 2
    for call in send.await_args_list:
        assert (
            call.kwargs["msg_type"] == 7
            and not {"markdown", "keyboard"} & call.kwargs.keys()
        )
    assert (
        base64.b64decode(upload.await_args.kwargs["json"]["file_data"]) == b"fake-image"
    )
    plugin.context.llm_generate.assert_not_awaited()


async def test_failed_render_uses_plain_text(receiver, monkeypatch):
    plugin, client = receiver
    plugin.cfg.push_mode = "图片推送"
    monkeypatch.setattr(
        "src.core.plugin.render_push_image", Mock(side_effect=OSError("字体不可用"))
    )
    assert (await post(client)).status == 202
    await plugin.queue.join()
    chain = plugin.context.send_message.await_args.args[1]
    assert not chain.use_markdown_ and isinstance(chain.chain[0], Plain)
    assert "修复通知" in chain.get_plain_text()


def test_long_image_content():
    pytest.importorskip("astrbot.core.utils.t2i.local_strategy")
    try:
        image = render_push_image(
            "release", "🚀 正式发布 · 1.0.0\n" + "很长的发布说明" * 2000
        )
    except OSError as exc:
        if "中文" in str(exc):
            pytest.skip("测试环境未安装中文字体")
        raise
    assert image.startswith(b"\x89PNG") and len(image) < 1024 * 1024
