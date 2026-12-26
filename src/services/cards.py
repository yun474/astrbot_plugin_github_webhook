"""独立处理聊天预览，不占用原消息的响应，也不阻塞 Webhook 推送。"""

import asyncio
import hashlib
import time
from collections import OrderedDict
from contextlib import suppress

import aiohttp
from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import Image, Plain

from ..core.qq import QQ_PLATFORMS, append_buttons
from ..formatters.markdown import escape_text, link
from .github_links import extract_links

MAX_IMAGE = 2 * 1024 * 1024
CACHE_BYTES = 12 * 1024 * 1024
CACHE_SECONDS = 600
# GitHub 对不存在或不可访问的资源也会返回 HTTP 200，按内容排除已知的通用占位图。
_PLACEHOLDER_SHA256 = "74f3b5add54f7102230ed682fbf9d23b5b3a78e6229dbfd49719748e7b806988"


class CardService:
    def __init__(self, context, cfg, supports_markdown):
        self.context = context
        self.cfg = cfg
        self.supports_markdown = supports_markdown
        self.queue = asyncio.Queue(maxsize=24)
        self.worker = None
        self.pending = set()
        self.rates = OrderedDict()
        self.recent = OrderedDict()
        self.cache = OrderedDict()
        self.cache_bytes = 0

    def start(self):
        if self.worker is None and self.cfg.card_scope != "关闭":
            self.worker = asyncio.create_task(self._run())

    async def close(self):
        if self.worker:
            self.worker.cancel()
            with suppress(asyncio.CancelledError):
                await self.worker
            self.worker = None
        while not self.queue.empty():
            self.queue.get_nowait()
            self.queue.task_done()
        self.pending.clear()
        self.rates.clear()
        self.recent.clear()
        self.cache.clear()
        self.cache_bytes = 0

    def submit(self, event):
        if not self.worker or self.worker.done():
            return
        umo = event.unified_msg_origin
        if self.cfg.card_scope != "全部会话" and umo not in self.cfg.card_targets:
            return
        if event.get_self_id() and str(event.get_self_id()) == str(
            event.get_sender_id()
        ):
            return
        now = time.monotonic()
        for item in extract_links(event.get_message_str(), self.cfg.card_limit):
            key = (umo, item.key)
            if key in self.pending or self.recent.get(key, 0) > now:
                continue
            # 同一会话连续发送不同链接时也要限流，额度与 Webhook 相互独立。
            recent = [t for t in self.rates.get(umo, ()) if now - t < 60]
            if len(recent) >= 6 or self.queue.full():
                return
            # 只保存会话和规范化路径，不持有原事件或模型上下文。
            self.queue.put_nowait((umo, item, now))
            self.pending.add(key)
            self.rates[umo] = [*recent, now]
            self.rates.move_to_end(umo)
            if len(self.rates) > 1024:
                self.rates.popitem(last=False)

    async def _run(self):
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=8),
            trust_env=True,
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            while True:
                umo, item, queued = await self.queue.get()
                key = (umo, item.key)
                try:
                    if time.monotonic() - queued > 45:
                        continue
                    chain = await self._build(session, umo, item)
                    if chain is None:
                        continue
                    sent = await asyncio.wait_for(
                        self.context.send_message(umo, chain), timeout=15
                    )
                    if sent and self.cfg.card_cooldown:
                        self.recent[key] = time.monotonic() + self.cfg.card_cooldown
                        self.recent.move_to_end(key)
                        if len(self.recent) > 1024:
                            self.recent.popitem(last=False)
                except Exception as exc:
                    logger.warning(
                        f"GitHub 卡片发送失败，已保留原消息处理流程（{type(exc).__name__}）"
                    )
                finally:
                    self.pending.discard(key)
                    self.queue.task_done()

    async def _build(self, session, umo, item):
        platform = self.context.get_platform_inst(umo.split(":", 1)[0])
        if platform is None:
            raise RuntimeError("找不到卡片目标平台")
        qq = platform.meta().name in QQ_PLATFORMS
        mode = self.cfg.card_style
        url = item.image_url(int(time.time() // CACHE_SECONDS))
        image = await self._image(session, item.key, url)
        if image is None:
            return None
        if qq and mode == "Markdown" and self.supports_markdown:
            caption = f"**{escape_text(item.repo)}** · {link(item.title, item.url)}"
            chain = MessageChain([Plain(f"{caption}\n\n![GitHub]({url})")])
            chain.use_markdown(True)
        else:
            chain = MessageChain([Image.fromBytes(image)])
            if hasattr(chain, "use_markdown"):
                chain.use_markdown(False)
        if qq and mode != "图片":
            append_buttons(chain, item.buttons())
        return chain

    async def _image(self, session, key, url):
        now = time.monotonic()
        if key in self.cache:
            expires, data = self.cache.pop(key)
            if expires > now:
                self.cache[key] = (expires, data)
                return data
            self.cache_bytes -= len(data or b"")
        # 不跟随重定向，不转发聊天中的查询参数、锚点或 GitHub 凭据。
        async with session.get(url, allow_redirects=False) as response:
            if response.status != 200 or response.content_type not in {
                "image/png",
                "image/jpeg",
                "image/webp",
            }:
                raise ValueError("OpenGraph 未返回图片")
            buf = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                if len(buf) + len(chunk) > MAX_IMAGE:
                    raise ValueError("卡片图片过大")
                buf.extend(chunk)
        if not buf:
            raise ValueError("卡片图片为空")
        data = (
            None
            if hashlib.sha256(buf).hexdigest() == _PLACEHOLDER_SHA256
            else bytes(buf)
        )
        self.cache[key] = (now + CACHE_SECONDS, data)
        self.cache_bytes += len(data or b"")
        while self.cache_bytes > CACHE_BYTES or len(self.cache) > 64:
            _, (_, old) = self.cache.popitem(last=False)
            self.cache_bytes -= len(old or b"")
        return data
