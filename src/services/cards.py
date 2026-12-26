"""独立处理聊天预览，不占用原消息的响应，也不阻塞 Webhook 推送。"""

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from contextlib import suppress

import aiohttp
from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import Image, Plain

from ..core.qq import QQ_PLATFORMS
from ..formatters.link_card import basic_card, make_card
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
        self.text_cache = OrderedDict()
        self.api_resume = 0.0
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
        self.text_cache.clear()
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
            # Markdown 只访问公开 API，不继承本机 .netrc 的登录信息。
            trust_env=self.cfg.card_style == "图片",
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
        if self.cfg.card_style == "Markdown":
            card = await self._text_card(session, item)
            if card is None:
                return None
            markdown = self.supports_markdown and platform.meta().name in QQ_PLATFORMS
            text = card.render(item, markdown, self.cfg.color_status)
            chain = MessageChain([Plain(text)])
        else:
            markdown = False
            url = item.image_url(int(time.time() // CACHE_SECONDS))
            image = await self._image(session, item.key, url)
            if image is None:
                return None
            chain = MessageChain([Image.fromBytes(image)])
        if hasattr(chain, "use_markdown"):
            chain.use_markdown(markdown)
        return chain

    async def _text_card(self, session, item):
        now = time.monotonic()
        cached = self.text_cache.get(item.key)
        if cached and now < cached[0]:
            self.text_cache.move_to_end(item.key)
            return cached[1]
        if now < self.api_resume:
            return basic_card(item)
        try:
            async with session.get(
                item.api_url,
                allow_redirects=False,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "AstrBot-GitHub-Webhook",
                },
                timeout=aiohttp.ClientTimeout(total=5),
            ) as response:
                if (
                    response.status in (403, 429)
                    or response.headers.get("X-RateLimit-Remaining") == "0"
                ):
                    self._pause_api(response.headers)
                if response.status in (404, 410, 451):
                    card = None
                elif response.status == 200:
                    # 大型提交可能带有完整补丁，限制单次读取和解析的字节数。
                    buf = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        if len(buf) + len(chunk) > 1024 * 1024:
                            return basic_card(item)
                        buf.extend(chunk)
                    data = json.loads(buf)
                    if not isinstance(data, dict) or not data.get(
                        "id", data.get("sha")
                    ):
                        return basic_card(item)
                    if data.get("private") or data.get("visibility") in {
                        "internal",
                        "private",
                    }:
                        return None
                    if not item.detail and "open_issues_count" in data:
                        await self._repo_counts(session, item, data)
                    card = make_card(item, data)
                else:
                    return basic_card(item)
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            ValueError,
            RecursionError,
            TypeError,
            AttributeError,
        ) as exc:
            logger.debug(f"GitHub 详情暂不可用，使用链接摘要（{type(exc).__name__}）")
            return basic_card(item)
        self.text_cache[item.key] = (now + (CACHE_SECONDS if card else 60), card)
        self.text_cache.move_to_end(item.key)
        if len(self.text_cache) > 128:
            self.text_cache.popitem(last=False)
        return card

    async def _repo_counts(self, session, item, data):
        # GitHub 仓库的开放总数包含 PR。只取每页一条的末页页码，避免遍历列表。
        total = data.get("open_issues_count")
        if type(total) is not int or total < 0:
            return
        if total == 0:
            data["issues_open"] = data["pulls_open"] = 0
        if time.monotonic() < self.api_resume:
            return
        paths = ["contributors?per_page=1"]
        if total:
            paths.append("pulls?state=open&per_page=1")
        counts = await asyncio.gather(
            *(self._page_count(session, f"{item.api_url}/{path}") for path in paths)
        )
        data["contributors_count"] = counts[0]
        if total and counts[1] is not None:
            pulls = counts[1]
            data["pulls_open"] = pulls
            # 两次读取之间可能有新 PR，遇到不一致的数据时省略无法推断的数字。
            if total >= pulls:
                data["issues_open"] = total - pulls

    async def _page_count(self, session, url):
        try:
            async with session.get(
                url,
                allow_redirects=False,
                headers={"User-Agent": "AstrBot-GitHub-Webhook"},
                timeout=aiohttp.ClientTimeout(total=3),
            ) as response:
                if (
                    response.status in (403, 429)
                    or response.headers.get("X-RateLimit-Remaining") == "0"
                ):
                    self._pause_api(response.headers)
                if response.status == 204:
                    return 0
                if response.status != 200:
                    return None
                if response.headers.get("Link"):
                    # 只读分页数字，绝不请求响应中的跳转地址。
                    last = response.links.get("last")
                    if not last:
                        return None
                    page = int(last["url"].query["page"])
                    return page if page > 0 else None
                # 空列表或只有一项时 GitHub 不返回分页头。
                buf = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    if len(buf) + len(chunk) > 256 * 1024:
                        return None
                    buf.extend(chunk)
                entries = json.loads(buf)
                if isinstance(entries, list) and len(entries) <= 1:
                    return len(entries)
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            ValueError,
            RecursionError,
            TypeError,
            KeyError,
            AttributeError,
        ):
            pass
        return None

    def _pause_api(self, headers):
        # 达到匿名配额后先用缓存或简版摘要，不在每条群消息上重复请求。
        delay = 60
        retry = headers.get("Retry-After", "")
        reset = headers.get("X-RateLimit-Reset", "")
        if retry.isdecimal():
            delay = int(retry)
        elif reset.isdecimal() and headers.get("X-RateLimit-Remaining") == "0":
            delay = int(reset) - time.time() + 1
        self.api_resume = max(
            self.api_resume, time.monotonic() + max(1, min(delay, 3601))
        )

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
