# 🎮 MemDeck

通用智能体记忆管理器。在你自己的机器上浏览、搜索、编辑和管理多个后端中的
AI 智能体记忆。

> [English（权威版本）](README.md) | 简体中文
>
> 英文版 README 是权威版本，本翻译可能会滞后于英文版更新。

## 功能

- 📋 **浏览** — 分页列表，支持分类与日期筛选
- 🔍 **搜索** — 语义搜索（在后端支持时可用）
- ✏️ **编辑 / 创建 / 删除** — 完整的增删改查，支持元数据编辑
- 🧩 **后端** — 目前支持 mem0；基于能力声明（capability）的抽象，便于扩展更多后端
- 🔒 **本地且私有** — 默认绑定 127.0.0.1，无遥测，你的 API 密钥除了发送给你配置的后端外，
  绝不会离开你的机器
- 🎨 **液态玻璃（Liquid Glass）UI** — 浅色主题，无需构建步骤

## 安装与运行

**前置条件：** Python 3.10+（已测试 3.10–3.13）。零运行时依赖 —
MemDeck 纯标准库实现。

**推荐使用 [pipx](https://pipx.pypa.io) 安装** — 独立环境，
`memdeck` 命令直接进入 PATH：

```bash
# 直接从本仓库安装，无需 clone
pipx install git+https://github.com/ShawFenng/MemDeck

# 或从本地 clone 安装（便于本地改造）
git clone https://github.com/ShawFenng/MemDeck && cd MemDeck
pipx install .
```

**其他方式：**

```bash
# uv 用户
uv tool install git+https://github.com/ShawFenng/MemDeck

# 普通 pip（安装到当前对应环境）
pip install git+https://github.com/ShawFenng/MemDeck
```

后续升级使用 `pipx upgrade memdeck`（或 `uv tool upgrade memdeck`）。

**运行：**

```bash
memdeck               # 打开 http://localhost:8765
```

首次运行时 MemDeck 会显示配置向导：选择后端、输入服务器地址和 API 密钥、
测试连接、保存。配置文件写入 `~/.memdeck/config.json`（权限 0600）。
不想走向导？仅用环境变量即可完成全部配置、无需任何配置文件 — 见下文。

## 配置

`~/.memdeck/config.json`：

```json
{
  "backend": "mem0",
  "mem0": {
    "host": "https://your-mem0-instance.example.com",
    "api_key": "your-api-key",
    "user_id": "your-user-id",
    "agent_id": "your-agent-id"
  },
  "ui": { "category_key": "category" }
}
```

环境变量会覆盖配置文件 — 仅用环境变量即可完成配置，无需文件：

| 变量 | 覆盖项 |
|---|---|
| `MEMDECK_BACKEND` | `backend` |
| `MEMDECK_MEM0_HOST` | `mem0.host` |
| `MEMDECK_MEM0_API_KEY` | `mem0.api_key` |
| `MEMDECK_MEM0_USER_ID` | `mem0.user_id` |
| `MEMDECK_MEM0_AGENT_ID` | `mem0.agent_id` |
| `MEMDECK_CATEGORY_KEY` | `ui.category_key` |

需要更换 API 密钥？使用应用内的设置面板（侧栏的 ⚙ 按钮）：确认当前密钥、
输入新密钥，MemDeck 会先向后端验证新密钥、通过后再保存 — 无需重启。
`memdeck --setup` 仍会重新运行完整向导；直接编辑 `~/.memdeck/config.json`
的改动在下次启动时生效。当设置了 `MEMDECK_MEM0_API_KEY` 时，面板会以环境
变量为准。分类标签来自 `metadata[category_key]` — 将其设为 `__strategy__`
可管理由 hermes 时代智能体写入的记忆。

## 安全说明

- 默认绑定 `127.0.0.1`（`--host` 会对外暴露 — 请清楚自己在做什么）。
- 拒绝跨源写操作（Origin / `Sec-Fetch-Site` / `Content-Type` 检查）以及
  DNS 重绑定攻击（Host 头白名单）。
- 配置（setup）API 仅在未配置状态下可写，因此恶意页面无法覆盖你的配置。
- 在设置面板中修改 API 密钥需要提供当前密钥（恒时比较），且新密钥须通过
  后端连通性验证后才会保存。
- API 密钥存储在 `~/.memdeck/config.json`（0600）或通过环境变量提供；
  绝不会在 UI 中渲染，也不会被任何 API 返回。
- MemDeck **不做**的事情：无遥测、不记录记忆内容、除你配置的后端外
  不调用任何第三方服务。

## 截图

首次运行的配置向导 — 连接你的记忆后端，测试，即用：

![配置向导](docs/screenshots/wizard.png)

主界面 — 分类标签与配色从你的数据中动态发现，并非硬编码：

![主界面](docs/screenshots/main.png)

（截图为针对 mock 后端的演示数据。）

## 新增后端

参见 [docs/backends.md](docs/backends.md)（英文）。

## 开发

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check src tests
```

## 贡献

参见 [CONTRIBUTING.md](CONTRIBUTING.md)（英文）。

## 许可证

MIT
