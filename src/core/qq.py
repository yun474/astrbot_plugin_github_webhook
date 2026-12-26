"""QQ 官方适配器兼容处理。"""

from astrbot.api import message_components as components

QQ_PLATFORMS = {"qq_official", "qq_official_webhook"}


def prepare_group(platform, target):
    """在发送前检查 QQ 群会话，避免适配器静默跳过并被记为成功。"""
    _, kind, session = target.split(":", 2)
    if kind == "FriendMessage":
        return
    if kind != "GroupMessage":
        raise RuntimeError("QQ 官方仅支持群聊和私聊推送")
    # 与适配器拆分独立会话的规则一致。频道与群聊共用 GroupMessage。
    group_id = session.rsplit("_", 1)[-1]
    scenes = getattr(platform, "_session_scene", None)
    if not isinstance(scenes, dict):
        return
    scene = scenes.get(group_id)
    if scene is None:
        remember = getattr(platform, "remember_session_scene", None)
        # 重启后仅为明确配置的群 OpenID 恢复场景，绝不覆盖已识别的频道。
        if not group_id or group_id.isdecimal() or not callable(remember):
            raise RuntimeError("无法确认 QQ 群会话，请先在目标群 @机器人")
        if getattr(platform, "_allow_group_proactive_send", False):
            remember(group_id, "group")
            scene = scenes.get(group_id)
    if scene != "group" or not getattr(platform, "_allow_group_proactive_send", False):
        raise RuntimeError("QQ 群会话尚未就绪或不允许主动发送")


def append_buttons(chain, links):
    button = getattr(components, "Button", None)
    row = getattr(components, "ActionRow", None)
    if not links or not row or not hasattr(button, "UrlAction"):
        return
    chain.chain.append(
        row(
            buttons=[
                button(id=f"github-{i}", label=label, action=button.UrlAction(url=url))
                for i, (label, url) in enumerate(links)
            ]
        )
    )
