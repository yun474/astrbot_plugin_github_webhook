# 使用示例

以下为演示数据，使用插件的默认 Markdown 模板。兼容的 QQ 官方适配器会在正文下方附加跳转按钮。

## push

```markdown
# 📦 GitHub Push

> **yun474/astrbot\_plugin\_github\_webhook** · main

**yun474** 推送了 **3 条提交**

- [8a305b3](https://github.com/yun474/astrbot_plugin_github_webhook/commit/8a305b3)  新增 Star 和取消星标通知
- [da6f6f4](https://github.com/yun474/astrbot_plugin_github_webhook/commit/da6f6f4)  更新版本与变更日志
- [7c7329c](https://github.com/yun474/astrbot_plugin_github_webhook/commit/7c7329c)  支持 QQ 官方 Markdown 推送

[查看全部变更 →](https://github.com/yun474/astrbot_plugin_github_webhook/compare/b1c36c4...8a305b3)
```

按钮为查看仓库、全部变更。

## release

```markdown
# 🚀 GitHub Release

> **yun474/astrbot\_plugin\_github\_webhook** · v0\.6\.0

**正式发布** · yun474

[会话白名单与新版通知](https://github.com/yun474/astrbot_plugin_github_webhook/releases/tag/v0.6.0)

修复重启后群聊漏推，支持多会话订阅、分支过滤和工作流运行结果通知。
```

按钮为查看仓库、查看版本。

## pull_request

```markdown
# 🔀 GitHub Pull Request

> **yun474/astrbot\_plugin\_github\_webhook** · PR \#26

**已合并** · yun474

[修复机器人重启后的首条群通知](https://github.com/yun474/astrbot_plugin_github_webhook/pull/26)

fix/qq\-reconnect → **main**
```

按钮为查看仓库、查看 PR。

## workflow_run

```markdown
# ❌ GitHub Actions

> **yun474/astrbot\_plugin\_github\_webhook** · main

**运行失败** · [Build & Test \#42](https://github.com/yun474/astrbot_plugin_github_webhook/actions/runs/42)

检查 Python 3\.12 兼容性
```

按钮为查看仓库、运行日志。

## issues

```markdown
# 📋 GitHub Issue

> **yun474/astrbot\_plugin\_github\_webhook** · Issue \#27

**新建** · yun474

[支持仅在工作流失败时通知](https://github.com/yun474/astrbot_plugin_github_webhook/issues/27)
```

按钮为查看仓库、查看 Issue。

## star

```markdown
# ⭐ 收到新的 Star

> **yun474/astrbot\_plugin\_github\_webhook** · **当前 Star**：128

**octocat** **点亮了星标**

[查看仓库 →](https://github.com/yun474/astrbot_plugin_github_webhook)
```

按钮为查看仓库。

## Ping 事件

签名有效的 Ping 请求会收到 HTTP 200 和 `Pong`，不会触发聊天消息。

## 自定义消息

### 使用 LLM 生成

配置 `push_mode = "LLM 改写"` 后，插件会使用 LLM 生成个性化消息。

1. 在 AstrBot WebUI 中配置好 LLM Provider
2. 在插件配置中将 `push_mode` 选择为“LLM 改写”
3. （可选）配置 `agent_system_prompt` 自定义消息风格
4. （可选）配置 `llm_provider_id` 指定使用的模型

查看 [配置文档](02-configuration.md) 了解 LLM 相关配置详情。

### 使用 Prompt 示例

在 `templates/` 目录中提供了预置的系统提示词：

- [默认 Prompt](../templates/default.md) - 通用 GitHub 事件消息生成提示词

使用方法：
1. 打开 Prompt 文件
2. 复制提示词内容
3. 粘贴到插件配置的 `agent_system_prompt` 字段

## 相关文档

- [配置说明](02-configuration.md) - 了解如何配置消息生成方式
- [故障排查](05-troubleshooting.md) - LLM 相关问题排查
