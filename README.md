# Feishu Bot Control MCP (`feishu-bot-control-mcp`)

零第三方依赖的 Python stdio MCP Server：让 AI Agent **以真实用户身份（Feishu User OAuth + 自动续期）** 操作飞书，控制任意飞书机器人（发指令、读回执、传文件/视频、下载附件），并可选搭配本地 PC 反向隧道桥接器。

> **如果你是 AI Agent**：请直接阅读 [`AGENT_SETUP.md`](./AGENT_SETUP.md)，按步骤向用户索取飞书 App ID / Secret 并完成一键授权与 MCP 接入。

## 提供工具

| 工具名 | 作用 |
| :--- | :--- |
| `feishu_list_chats` | 列出可见的飞书群聊/私聊，支持关键字过滤定位目标机器人 `chat_id` |
| `feishu_send_message` | 以当前用户身份向 `chat_id` / `open_id` 发送文本消息 |
| `feishu_read_messages` | 读取聊天最新消息（检查机器人回执、进度与附件 key） |
| `feishu_download_attachment` | 下载消息中的图片/视频/文件到本地目录 |
| `feishu_send_file` | 上传本地图片/视频/文档（<= 30MB）并发送给飞书机器人 |
| `feishu_get_muse_fleet` | 读取本地 `muse_fleet_registry.json` 路由表，按能力/负载挑选机器人 |

## 快速开始

1. 克隆仓库并复制模板：
   ```bash
   git clone https://github.com/ke971225-prog/feishu-bot-control-mcp.git
   cd feishu-bot-control-mcp
   cp .env.example .env
   ```
2. 在 `.env` 中填入飞书自建应用的 `FEISHU_USER_APP_ID` 和 `FEISHU_USER_APP_SECRET`。
3. 运行一次交互式 OAuth 授权（自动打开浏览器扫码确认，获取 `refresh_token`）：
   ```bash
   python -X utf8 feishu_oauth_login.py
   ```
4. 将 `feishu_muse_mcp.py` 配置到你的 Agent MCP 客户端（详见 [`AGENT_SETUP.md`](./AGENT_SETUP.md)）。
