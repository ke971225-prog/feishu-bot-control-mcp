# AGENT_SETUP.md — Feishu Bot Control MCP 自动化部署指南

本文档面向任意 AI Agent。严格按以下步骤即可帮用户完成飞书开放平台配置、OAuth 授权、MCP 接入与自检。

---

## 1. 前置检查

```powershell
python --version   # 需要 Python 3.9+（纯标准库，无需 pip install）
```

---

## 2. 需要向用户索取的参数

请引导用户到 **飞书开放平台 (open.feishu.cn)** 创建一个「企业自建应用」，并向用户索取：
1. `FEISHU_USER_APP_ID`（形如 `cli_xxxxxxxx`）
2. `FEISHU_USER_APP_SECRET`
3. （可选）下载保存目录 `MUSE_DOWNLOAD_DIR`（默认 `~/Downloads/FeishuDownloads`）

### 飞书后台必须配置的 2 项（否则授权必失败）
1. **安全设置 → 重定向 URL**：必须精确添加 `http://127.0.0.1:18765/callback`
2. **权限管理 → 开通用户身份权限（User Access Token Scopes）**：
   - `im:message`
   - `im:message.send_as_user`
   - `im:message:readonly`
   - `im:message.group_msg:get_as_user`
   - `im:message.p2p_msg:get_as_user`
   - `im:chat:readonly`
   - `im:chat`
   - `im:resource`
   - `contact:user.base:readonly`
   - `offline_access`（**极其关键**，不开通则拿不到 `refresh_token`，Token 2 小时后必过期）
   - 开通权限后**必须发布一个应用版本**使其生效。

---

## 3. 写入配置与完成一次 OAuth 授权

```powershell
cd <REPO_DIR>
Copy-Item .env.example .env
# 将用户提供的 FEISHU_USER_APP_ID 与 FEISHU_USER_APP_SECRET 写入 .env
# 提醒用户运行一次性扫码授权（脚本会启动 127.0.0.1:18765 监听并打开浏览器）：
python -X utf8 feishu_oauth_login.py
```

授权成功后同目录会生成 `feishu_tokens.json`（已列入 `.gitignore`）。

---

## 4. 各 Agent 客户端 MCP 接入模板

```json
{
  "mcpServers": {
    "feishu-muse": {
      "command": "python",
      "args": ["-X", "utf8", "<REPO_DIR>/feishu_muse_mcp.py"],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8"
      }
    }
  }
}
```

> **Windows 必加参数**：`args` 里的 `"-X", "utf8"` 与 `PYTHONUTF8=1` 缺一不可，否则发送/读取中文飞书消息会触发 GBK 编码崩溃或乱码。

---

## 5. 端到端自检命令

```powershell
# 发送 JSON-RPC initialize + tools/list 校验 MCP 协议是否正常
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1.0"}}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | python -X utf8 feishu_muse_mcp.py
```

预期返回包含 `feishu_list_chats`、`feishu_send_message` 等 6 个工具定义。

---

## 6. 真实踩坑与避坑清单

1. **`refresh_token` 为空导致 2 小时掉线**：飞书默认不给 `refresh_token`，必须同时在后台开通 `offline_access` 权限并在授权 URL 请求 `/open-apis/authen/v2/oauth/token`（本代码已内置 v2 续期逻辑）。
2. **Windows stdio 编码崩溃**：PowerShell / 部分 Agent 启动子进程时默认编码不是 UTF-8，必须在 MCP 配置里显式加 `-X utf8` 与 `PYTHONUTF8=1`。
3. **18765 端口占用**：执行 `feishu_oauth_login.py` 前确保没有其他程序占用 `127.0.0.1:18765`。
4. **群聊里 `@机器人`**：如需向多机器人群发消息，先用 `feishu_list_chats` 找到目标 `chat_id`，不要混淆 `open_id` 与 `chat_id`。
