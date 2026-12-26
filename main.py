"""AstrBot GitHub Webhook plugin entry point."""

from astrbot.api.star import Context, Star

from .src.core.plugin import GitHubWebhookPlugin


class PluginEntry(Star):
    """Manage the webhook receiver with the AstrBot plugin lifecycle."""

    def __init__(self, context: Context, config):
        super().__init__(context)
        self._plugin = GitHubWebhookPlugin(context, config)

    async def initialize(self):
        await self._plugin.start_server()

    async def terminate(self):
        await self._plugin.terminate()
