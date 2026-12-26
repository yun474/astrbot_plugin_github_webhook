"""GitHub 事件通知与聊天链接预览。"""

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

from .src.core.plugin import GitHubWebhookPlugin
from .src.services.cards import CardService
from .src.services.github_links import GITHUB_PATTERN


class PluginEntry(Star):
    """接收 Webhook 并为聊天中的 GitHub 链接生成预览。"""

    def __init__(self, context: Context, config):
        super().__init__(context)
        self._plugin = GitHubWebhookPlugin(context, config)
        self.cards = CardService(
            context, self._plugin.cfg, self._plugin.supports_qq_markdown
        )

    async def initialize(self):
        await self._plugin.start_server()
        self.cards.start()

    @filter.regex(GITHUB_PATTERN)
    async def preview_github_links(self, event: AstrMessageEvent):
        """预览当前会话的 GitHub 链接，保留原消息的唤醒及后续处理。"""
        # event.send 或 yield 结果会令框架跳过默认 LLM，监听器只负责入队。
        try:
            self.cards.submit(event)
        except Exception as exc:
            logger.warning(f"GitHub 链接解析失败（{type(exc).__name__}）")

    async def terminate(self):
        try:
            await self.cards.close()
        finally:
            await self._plugin.terminate()
