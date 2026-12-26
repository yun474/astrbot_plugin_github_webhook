"""Plugin settings, including defaults for existing installations."""

import re

from astrbot.api import logger


class PluginConfig:
    def __init__(self, config):
        self.port = int(config.get("port", 8080))
        raw = config.get("target_umo", [])
        # 旧版保存单个字符串，保留原键并迁移为会话选择器需要的列表。
        values = ([raw] if raw.strip() else []) if isinstance(raw, str) else raw
        self.targets = self._targets(values, "target_umo")
        self.card_scope = config.get("card_scope", "跟随推送白名单")
        self.card_targets = frozenset(
            self.targets
            if self.card_scope == "跟随推送白名单"
            else self._targets(config.get("card_targets", []), "card_targets")
        )
        self.card_style = config.get("card_style", "图片")
        old_buttons = self.card_style == "图片和按钮"
        if old_buttons:
            self.card_style = "图片"
        self.card_limit = int(config.get("card_limit", 2))
        self.card_cooldown = int(config.get("card_cooldown", 60))
        if self.card_scope not in {"关闭", "跟随推送白名单", "指定会话", "全部会话"}:
            raise ValueError("无效的链接卡片会话范围")
        if self.card_style not in {"图片", "Markdown"}:
            raise ValueError("无效的链接卡片样式")
        if not 1 <= self.card_limit <= 5 or not 0 <= self.card_cooldown <= 600:
            raise ValueError("卡片数量须为 1 至 5，冷却时间须为 0 至 600 秒")
        self.events = frozenset(
            self._strings(
                config.get(
                    "events",
                    [
                        "push",
                        "issues",
                        "pull_request",
                        "star",
                        "release",
                        "workflow_run",
                    ],
                ),
                "events",
            )
        )
        self.branches = self._strings(config.get("branches", []), "branches")
        self.actions_failures_only = config.get("actions_failures_only", False)
        self.show_buttons = config.get("show_buttons", True)
        self.color_status = config.get("color_status", False)
        self.webhook_secret = config.get("webhook_secret", "")
        self.rate_limit = int(config.get("rate_limit", 10))
        self.push_mode = config.get("push_mode", "Markdown 推送")
        self.llm_timeout_fallback_md = config.get("llm_timeout_fallback_md", True)
        self.qq_mention_openid = config.get("qq_mention_openid", "").strip()
        self.llm_provider_id = config.get("llm_provider_id", "")
        self.agent_timeout = int(config.get("agent_timeout", 60))
        self.agent_system_prompt = config.get("agent_system_prompt", "")

        if self.push_mode not in {"原生文本", "Markdown 推送", "图片推送", "LLM 改写"}:
            raise ValueError("push_mode must select exactly one supported mode")

        if self.qq_mention_openid and not re.fullmatch(
            r"[A-Za-z0-9_-]+", self.qq_mention_openid
        ):
            raise ValueError("qq_mention_openid must be an OpenID, not an @ tag")

        if not 0 <= self.port <= 65535:
            raise ValueError("port must be between 0 and 65535")
        if self.rate_limit < 0 or self.agent_timeout <= 0:
            raise ValueError(
                "rate_limit must be nonnegative and agent_timeout positive"
            )
        if not self.targets:
            logger.warning("GitHub Webhook: 会话白名单为空，已暂停推送")
        if not self.webhook_secret:
            logger.warning("GitHub Webhook: 未启用签名验证")
        if (isinstance(raw, str) or old_buttons) and hasattr(config, "save_config"):
            config["target_umo"] = list(self.targets)
            if old_buttons:
                config["card_style"] = self.card_style
            config.save_config()

    @staticmethod
    def _strings(values, name):
        if not isinstance(values, list) or any(
            not isinstance(item, str) or not item.strip() for item in values
        ):
            raise ValueError(f"{name} 需要非空字符串组成的列表")
        return [item.strip() for item in values]

    @classmethod
    def _targets(cls, values, name):
        targets = tuple(dict.fromkeys(cls._strings(values, name)))
        for target in targets:
            parts = target.split(":", 2)
            if (
                len(parts) != 3
                or not all(parts)
                or parts[1] not in {"GroupMessage", "FriendMessage", "OtherMessage"}
            ):
                raise ValueError(f"{name} 必须是完整的 UMO")
        return targets
