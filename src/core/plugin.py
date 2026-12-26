"""Receive GitHub events and deliver notifications through AstrBot."""

import asyncio
import json
import re
import time
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass

from aiohttp import web
from astrbot.api import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import Image, Plain
from astrbot.api.star import Context
from packaging.version import Version

from ..formatters.push_image import render_push_image
from ..services.llm_service import generate_message
from ..utils.rate_limiter import RateLimiter
from ..utils.verify_signature import verify_signature
from .config import PluginConfig
from .events import HANDLERS, button_links, matches
from .qq import QQ_PLATFORMS, append_buttons, prepare_group

try:
    from astrbot.api.util import get_astrbot_version
except ImportError:
    # 兼容尚未提供公开版本查询接口的 AstrBot。
    from astrbot.core.config.default import VERSION

    def get_astrbot_version():
        return VERSION


@dataclass(frozen=True)
class Delivery:
    delivery_id: str
    event: str
    targets: tuple[str, ...]
    messages: dict[bool, str]
    links: tuple[tuple[str, str], ...] = ()


class GitHubWebhookPlugin:
    """Keep slow model and platform requests outside the HTTP response path."""

    def __init__(self, context: Context, config):
        self.context = context
        self.cfg = PluginConfig(config)
        self.app = web.Application()
        self.app.router.add_post("/webhook", self.handle_webhook)
        self.app.cleanup_ctx.append(self._worker_lifecycle)
        self.runner = None
        self.site = None
        self.queue = asyncio.Queue(maxsize=100)
        self.pending_deliveries = set()
        self.completed_deliveries = OrderedDict()
        self.accepting = False
        self.shutdown_timeout = 10
        self.supports_qq_markdown = Version(get_astrbot_version()) >= Version("4.28.0")
        self.rate_limiter = (
            RateLimiter(self.cfg.rate_limit) if self.cfg.rate_limit else None
        )

    async def _worker_lifecycle(self, app):
        worker = asyncio.create_task(self._process_queue())
        self.accepting = True
        try:
            yield
        finally:
            self.accepting = False
            try:
                await asyncio.wait_for(self.queue.join(), self.shutdown_timeout)
            except asyncio.TimeoutError:
                logger.warning(
                    "GitHub Webhook: shutdown timed out; unfinished notifications "
                    "must be redelivered from GitHub"
                )
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker
                while not self.queue.empty():
                    delivery_id = self.queue.get_nowait().delivery_id
                    logger.warning(
                        f"GitHub Webhook: unsent on shutdown, id={delivery_id or '(none)'}"
                    )
                    self.pending_deliveries.discard(delivery_id)
                    self.queue.task_done()

    async def start_server(self):
        if self.runner is not None:
            return
        self.runner = web.AppRunner(self.app)
        try:
            await self.runner.setup()
            self.site = web.TCPSite(self.runner, "0.0.0.0", self.cfg.port)
            await self.site.start()
        except Exception:
            await self.runner.cleanup()
            self.runner = None
            self.site = None
            raise
        logger.info(f"GitHub Webhook: listening on port {self.cfg.port}")

    async def handle_webhook(self, request: web.Request):
        payload = await request.read()
        signature = request.headers.get("X-Hub-Signature-256", "")
        if self.cfg.webhook_secret and not verify_signature(
            payload, signature, self.cfg.webhook_secret
        ):
            return web.Response(status=401, text="Invalid or missing signature")
        try:
            data = json.loads(payload)
        except (ValueError, RecursionError):
            return web.Response(status=400, text="Invalid JSON")
        if not isinstance(data, dict):
            return web.Response(status=400, text="Expected a JSON object")

        event_type = request.headers.get("X-GitHub-Event", "unknown")
        if event_type == "ping":
            return web.Response(text="Pong")
        try:
            if not matches(self.cfg, event_type, data):
                return web.Response(status=204)
            # 每种格式只生成一次，队列不保存完整的 Webhook 请求体。
            messages = {}
            for markdown in (False, True):
                message = await HANDLERS[event_type](
                    data, self.context, markdown=markdown, color=self.cfg.color_status
                )
                if not message:
                    return web.Response(status=204)
                messages[markdown] = message
            links = button_links(event_type, data) if self.cfg.show_buttons else ()
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            IndexError,
            OverflowError,
        ):
            return web.Response(status=400, text="Invalid event payload")
        if not self.accepting or not self.cfg.targets:
            return web.Response(status=503, text="Receiver is not ready")

        delivery_id = request.headers.get("X-GitHub-Delivery", "")
        now = time.monotonic()
        while self.completed_deliveries:
            oldest_id, (completed_at, _) = next(iter(self.completed_deliveries.items()))
            if now - completed_at < 3600:
                break
            del self.completed_deliveries[oldest_id]
        if delivery_id and delivery_id in self.pending_deliveries:
            return web.Response(text="Already accepted")
        _, sent = self.completed_deliveries.get(delivery_id, (0, set()))
        targets = tuple(target for target in self.cfg.targets if target not in sent)
        if not targets:
            return web.Response(text="Already accepted")
        # 至少有一个可用会话才接收。部分失败时，重投只补发缺失的目标。
        for target in targets:
            try:
                self._resolve(target)
                break
            except RuntimeError as exc:
                reason = str(exc)
        else:
            return web.Response(status=503, text=reason)

        if self.queue.full():
            return web.Response(status=503, text="Notification queue is full")
        if self.rate_limiter:
            allowed, retry_after = await self.rate_limiter.is_allowed()
            if not allowed:
                return web.Response(
                    status=429,
                    text="Rate limit exceeded",
                    headers={"Retry-After": str(retry_after)},
                )
        try:
            self.queue.put_nowait(
                Delivery(delivery_id, event_type, targets, messages, links)
            )
        except asyncio.QueueFull:
            return web.Response(status=503, text="Notification queue is full")
        if delivery_id:
            self.pending_deliveries.add(delivery_id)
        return web.Response(status=202, text="Accepted for background delivery")

    def _resolve(self, target):
        platform = self.context.get_platform_inst(target.split(":", 1)[0])
        if platform is None:
            raise RuntimeError("Target platform is unavailable")
        if platform.meta().name not in QQ_PLATFORMS:
            return False
        markdown = self.cfg.push_mode in {"Markdown 推送", "LLM 改写"}
        if markdown and not self.supports_qq_markdown:
            raise RuntimeError("QQ Markdown requires AstrBot >= 4.28.0")
        prepare_group(platform, target)
        return markdown

    async def _deliver(self, item: Delivery, target: str, image: bytes | None = None):
        delivery_id = item.delivery_id
        try:
            markdown = self._resolve(target)
            message = item.messages[markdown]
            if self.cfg.push_mode == "LLM 改写":
                try:
                    message = await asyncio.wait_for(
                        generate_message(self, message, markdown, target),
                        timeout=self.cfg.agent_timeout,
                    )
                except asyncio.TimeoutError:
                    if not self.cfg.llm_timeout_fallback_md:
                        raise
                    logger.warning("GitHub Webhook: 模型超时，改用事件模板")
            # 模型调用期间适配器可能已经重连或被替换。
            if self._resolve(target) != markdown:
                raise RuntimeError("目标平台发生变化，请重新投递")
            if image is not None:
                chain = MessageChain([Image.fromBytes(image)])
                if hasattr(chain, "use_markdown"):
                    chain.use_markdown(False)
                await self._send_chain(target, chain)
            else:
                await self.send_message(message, markdown, target, item.links)
            if delivery_id:
                _, sent = self.completed_deliveries.pop(delivery_id, (0, set()))
                sent.add(target)
                self.completed_deliveries[delivery_id] = (time.monotonic(), sent)
                while len(self.completed_deliveries) > 1024:
                    self.completed_deliveries.popitem(last=False)
            logger.info(f"GitHub Webhook: 已交给适配器 {item.event}, id={delivery_id}")
        except Exception:
            logger.exception(
                f"GitHub Webhook: 会话白名单第 {self.cfg.targets.index(target) + 1} 项发送失败，"
                f"请修复后重投，id={delivery_id}"
            )

    async def _process_queue(self):
        while True:
            item = await self.queue.get()
            try:
                image = None
                if self.cfg.push_mode == "图片推送":
                    # 同一事件只排版一次，避免重复渲染阻塞事件循环。
                    try:
                        image = await asyncio.to_thread(
                            render_push_image, item.event, item.messages[False]
                        )
                    except Exception as exc:
                        logger.warning(
                            f"GitHub Webhook: 本地图片生成失败，使用原生文本（{type(exc).__name__}）"
                        )
                # 限制同时调用模型和发送消息的数量，相同会话保持事件顺序。
                for start in range(0, len(item.targets), 4):
                    await asyncio.gather(
                        *(
                            self._deliver(item, target, image)
                            for target in item.targets[start : start + 4]
                        )
                    )
            except asyncio.CancelledError:
                logger.warning(f"GitHub Webhook: 投递中断，id={item.delivery_id}")
                raise
            finally:
                self.pending_deliveries.discard(item.delivery_id)
                self.queue.task_done()

    async def send_message(self, message: str, markdown: bool, target: str, links=()):
        # 仓库文本和模型回复不能自行插入 QQ 提及标签，配置的艾特留到最后添加。
        message = re.sub(
            r"<(?=qqbot-at-(?:user|everyone)\b)", "＜", message, flags=re.I
        )
        if markdown and self.cfg.qq_mention_openid:
            message = (
                f'<qqbot-at-user id="{self.cfg.qq_mention_openid}" />\n\n{message}'
            )
        chain = MessageChain([Plain(message)])
        if hasattr(chain, "use_markdown"):
            chain.use_markdown(markdown)
        if markdown:
            append_buttons(chain, links)
        await self._send_chain(target, chain)

    async def _send_chain(self, target: str, chain: MessageChain):
        result = await asyncio.wait_for(
            self.context.send_message(target, chain), timeout=20
        )
        if not result:
            raise RuntimeError("发送时未找到目标平台")

    async def terminate(self):
        self.accepting = False
        if self.runner:
            await self.runner.cleanup()
            self.runner = None
            self.site = None
