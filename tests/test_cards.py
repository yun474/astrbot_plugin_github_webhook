"""验证 GitHub 链接边界、独立会话、去重和缓存。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from astrbot.api import message_components as components

from src.core.config import PluginConfig
from src.services.cards import MAX_IMAGE, CardService
from src.services.github_links import extract_links

GROUP = "qq:GroupMessage:g"
FRIEND = "qq:FriendMessage:u"
URL = "https://github.com/ioisma/HORIZON.PLUGINS"


@pytest.mark.parametrize(
    "text, key",
    [
        ("看看" + URL + "。", "ioisma/horizon.plugins"),
        ("github.com/ioisma/HORIZON.PLUGINS.git", "ioisma/horizon.plugins"),
        ("http://www.github.com/user/name-123/", "user/name-123"),
        ("[PR](" + URL + "/pull/24/files#diff-1)", "ioisma/horizon.plugins/pull/24"),
        (
            URL + "/issues/392?ref=history#comment-3",
            "ioisma/horizon.plugins/issues/392",
        ),
        (URL + "/commit/ABCD123", "ioisma/horizon.plugins/commit/abcd123"),
        (
            URL + "/releases/tag/Test/v0.2.3",
            "ioisma/horizon.plugins/releases/tag/Test/v0.2.3",
        ),
        (URL + "/blob/main/main.py#L1", "ioisma/horizon.plugins"),
    ],
)
def test_links(text, key):
    (item,) = extract_links(text, 2)
    assert item.key == key
    assert item.image_url(1).startswith("https://opengraph.githubassets.com/1/")
    assert "?" not in item.url and "#" not in item.url


@pytest.mark.parametrize(
    "text",
    [
        "https://notgithub.com/a/b",
        "https://github.com.example/a/b",
        "https://other.example/github.com/a/b",
        "test@github.com/a/b",
        "https://github.com/owner",
        "github.com/orgs/example",
        "github.com/u/..",
        URL + "/releases/tag/%2e%2e/foo",
        URL + "/commit/xyz",
        URL + "/pull/no",
        "https://github.com/u/r@elsewhere",
    ],
)
def test_skip_bad_links(text):
    assert not list(extract_links(text, 2))


def test_deduplicate_and_limit():
    links = list(
        extract_links(f"{URL}，{URL.lower()}/?a=2 {URL}/pull/2 {URL}/issues/3", 2)
    )
    assert [item.url for item in links] == [URL, URL + "/pull/2"]


def message(target=GROUP, text=URL, sender="person"):
    return SimpleNamespace(
        unified_msg_origin=target,
        get_message_str=lambda: text,
        get_self_id=lambda: "bot",
        get_sender_id=lambda: sender,
    )


@pytest.fixture
async def service(context):
    cfg = PluginConfig({"target_umo": [GROUP, FRIEND]})
    service = CardService(context, cfg, True)
    service._image = AsyncMock(return_value=b"png")
    service.start()
    try:
        yield service
    finally:
        await service.close()


async def test_only_send_to_origin_and_ignore_bot(service, context):
    service.submit(message(sender="bot"))
    service.submit(message("qq:GroupMessage:untargeted"))
    assert service.queue.empty()
    service.submit(message())
    service.submit(message())
    service.submit(message(FRIEND))
    await service.queue.join()
    service.submit(message())
    await service.queue.join()
    assert [c.args[0] for c in context.send_message.await_args_list] == [GROUP, FRIEND]
    assert all(
        isinstance(c.args[1].chain[0], components.Image)
        for c in context.send_message.await_args_list
    )


async def test_custom_whitelist_no_webhook_target(context):
    cfg = PluginConfig({"card_scope": "指定会话", "card_targets": [FRIEND]})
    service = CardService(context, cfg, True)
    service._image = AsyncMock(return_value=b"png")
    service.start()
    try:
        service.submit(message())
        service.submit(message(FRIEND))
        await service.queue.join()
        context.send_message.assert_awaited_once()
        assert context.send_message.await_args.args[0] == FRIEND
        assert not cfg.targets
    finally:
        await service.close()


async def test_error_not_cached_and_shutdown(service, context):
    service._image.side_effect = [TimeoutError(), b"img", b"img"]
    context.send_message.side_effect = [False, True]
    for _ in range(3):
        service.submit(message())
        await service.queue.join()
    assert context.send_message.await_count == 2
    assert len(service.recent) == 1
    service.cfg.card_scope = "全部会话"
    for i in range(40):
        service.submit(
            message(target=f"qq:GroupMessage:{i}", text=f"{URL}/issues/{i + 1}")
        )
    assert service.queue.full() and len(service.pending) == service.queue.maxsize
    await service.close()
    await asyncio.wait_for(service.queue.join(), 1)
    assert not service.pending and not service.worker


@pytest.mark.parametrize("style", ["Markdown", "图片和按钮"])
async def test_optional_styles(service, context, style):
    service.cfg.card_style = style
    service.submit(message(text=URL + "/pull/42?utm=tracker"))
    await service.queue.join()
    chain = context.send_message.await_args.args[1]
    if style == "Markdown":
        assert chain.use_markdown_ and "/pull/42" in chain.get_plain_text()
        assert "tracker" not in chain.get_plain_text()
        service._image.assert_awaited_once()
    else:
        assert isinstance(chain.chain[0], components.Image)
    if hasattr(components, "ActionRow"):
        assert [b.action.url for b in chain.chain[-1].buttons] == [
            URL,
            URL + "/pull/42",
        ]
    else:
        assert len(chain.chain) == 1


async def test_image_cache_and_size_limit(context):
    service = CardService(context, PluginConfig({}), True)
    response = AsyncMock(status=200, content_type="image/png")
    response.__aenter__.return_value = response

    async def chunks(n):
        yield b"png"

    response.content = SimpleNamespace(iter_chunked=chunks)
    session = SimpleNamespace(get=Mock(return_value=response))
    assert await service._image(session, "repo", "url") == b"png"
    assert await service._image(session, "repo", "url") == b"png"
    session.get.assert_called_once_with("url", allow_redirects=False)

    async def too_big(n):
        yield b"x" * (MAX_IMAGE + 1)

    response.content.iter_chunked = too_big
    with pytest.raises(ValueError):
        await service._image(session, "large", "url")
    assert service.cache_bytes == 3
    response.status = 302
    with pytest.raises(ValueError):
        await service._image(session, "redirect", "url")


async def test_session_rate_is_separate(service, context):
    for i in range(12):
        service.submit(message(text=f"{URL}/issues/{i + 1}"))
    service.submit(message(FRIEND))
    await service.queue.join()
    targets = [c.args[0] for c in context.send_message.await_args_list]
    assert targets.count(GROUP) == 6 and targets.count(FRIEND) == 1


async def test_placeholder_skipped_in_all_modes(service, context):
    service._image.return_value = None
    for mode in ["图片", "图片和按钮", "Markdown"]:
        service.cfg.card_style = mode
        service.submit(message())
        await service.queue.join()
    context.send_message.assert_not_awaited()
    assert not service.pending


async def test_cooldown_off_allows_resend(service, context):
    service.cfg.card_cooldown = 0
    for _ in range(2):
        service.submit(message())
        await service.queue.join()
    assert context.send_message.await_count == 2
