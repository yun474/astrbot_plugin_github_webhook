# 更新日志

本项目的所有重要变更都将记录在此文件中。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，
本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/) 规范。

## [0.7.0] - 2026-12-26

- 新增 GitHub 链接预览，支持带点仓库名、裸域名、多链接，以及 Issue、PR、Commit 和 Release 标签详情。
- 卡片通过独立后台队列发回原会话，保留唤醒词、@ 机器人和后续模型处理。下载或发送失败不打断对话。
- 新增独立会话选择器、单条上限、重复冷却、图片缓存和防刷屏限制。QQ 官方可选跳转按钮或 Markdown 图文。
- 不改变原有 Webhook 推送和订阅规则。

## [0.6.0] - 2026-12-26

- 推送会话白名单改用 AstrBot 会话多选器，自动迁移旧版单个 UMO。清空白名单即可停发。
- 修复 QQ 官方适配器重启后可能跳过首次群推送的问题。按会话去重，重投只补发未成功的目标。
- 新增 Release 发布和 Actions 运行结果通知，支持勾选事件、过滤分支和只接收 Actions 异常结果。
- 重排六种消息的 Markdown，增加可关闭的 GitHub 跳转按钮与可选 LaTeX 彩色状态。旧版 AstrBot 保留正文链接。
- 遮罩配置页密钥，按推送模式显示 LLM 选项。移除弃用的注册装饰器，优先使用公开的版本查询接口。

## [0.5.1] - 2026-10-01

- 新增点星与取消星标通知，Markdown 展示操作人、仓库、Star 数量和链接，沿用艾特及 LLM 改写设置。

## [0.5.0] - 2026-10-01

- 新增 QQ 官方机器人 Markdown 推送，支持配置 OpenID，由插件统一拼接开头的艾特标签。
- 原生文本、Markdown 推送、LLM 改写改为三个互斥选项；新增 LLM 超时回退 Markdown 开关。
- 完善 Webhook 签名校验、异步队列与投递去重，修复多提交展示及 PR 合并状态等问题。

## [0.4.1] - 2026-02-06

### 修复
- **#2**: 修复 `metadata.yaml` (`astrbot_plugin_github_webhook`) 与 `main.py` 的 `@register` 装饰器 (`github_webhook`) 之间的插件注册 ID 不匹配问题
- 该不匹配导致 AstrBot 注册了两个独立的插件，创建了一个无法正常卸载的空白/损坏的重复插件条目

### 更改
- 统一所有配置文件中的插件 ID 为 `astrbot_plugin_github_webhook`

## [0.4.0] - 2026-01-26

### 新增
- LLM 智能消息生成支持，支持自定义提示词
- 请求速率限制配置，防止消息轰炸
- Webhook 签名验证，增强安全性
- 全面的错误处理和日志记录
- 支持 Push、Issues 和 Pull Request 事件

### 更改
- 改进消息格式化，提升可读性
- 增强配置验证

## [0.3.0] - 2026-01-21

### 新增
- GitHub Webhook 插件首次发布
- 基础 Webhook 服务器实现
- 支持 GitHub Push、Issues 和 Pull Request 事件
- Webhook 服务器配置（端口、target_umo）
- 基础消息转发到聊天平台
