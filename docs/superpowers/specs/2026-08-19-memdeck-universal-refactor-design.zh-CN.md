# MemDeck v1 — 通用记忆管理器改造

> [English（权威版本）](2026-08-19-memdeck-universal-refactor-design.md) | 简体中文

日期：2026-08-19
状态：设计已确认，待实施

## 概述

将 MemDeck 从单一用途的 mem0 浏览工具（一个 1350 行脚本、纯中文界面、hermes
专属约定）改造为通用 agent 记忆管理器：能力驱动的后端抽象层、英文界面、加固的
本地安全、标准开源工程化。v1 范围：一个真实后端（mem0）+ 经过测试验证的抽象层，
使下一个后端可以低成本接入。

## 目标

1. **后端抽象** —— `MemoryBackend` 抽象基类 + 能力协商；mem0 适配器原样迁移
   全部现有 REST/时区逻辑，行为不变。
2. **去 hermes 化** —— 不再硬编码策略名、配色、配置路径；分类从数据中动态发现。
3. **英文界面** —— 全量改写文案；时间戳跟随 locale。
4. **安全加固** —— 本地服务防护（DNS rebinding、CSRF、XSS）与密钥管理
   （环境变量、首次运行网页引导、密钥永不回显）。
5. **开源配套** —— 标准 Python 包、测试、CI、文档。

## 非目标（v1）

- mem0 之外的后端（抽象层的目的是让*下一个*后端便宜，不是现在就交付）。
- 视觉重设计、暗色模式（保留现有液态玻璃视觉，仅改文案）。
- 记忆内容的脱敏/遮罩预览。
- i18n 框架（仅英文）、前端 JS 测试框架（维持无构建前端）。
- 后端插件 entry-point 发现机制（显式注册表字典即可）。
- 本地服务的多用户鉴权（单用户 localhost 工具）。

## 1. 项目结构

```
MemDeck/
├── pyproject.toml              # hatchling；零运行时依赖；memdeck 命令入口
├── README.md                   # 英文重写
├── README.zh-CN.md             # 中文译本（社区维护）
├── LICENSE / .gitignore        # 不变（MIT）
├── .github/workflows/ci.yml    # py 3.10–3.13：ruff + pytest
├── docs/backends.md            # 贡献者指南：如何编写后端
├── src/memdeck/
│   ├── __init__.py
│   ├── __main__.py             # python -m memdeck
│   ├── cli.py                  # 参数：--port --host --config --no-browser --setup --version
│   ├── config.py               # 加载 + 环境变量覆盖 + 原子保存（引导页的写入目标）
│   ├── server.py               # ThreadingHTTPServer、路由、安全中间件
│   ├── core.py                 # MemoryRecord、MemoryFilters、QueryEngine
│   ├── backends/
│   │   ├── __init__.py         # REGISTRY = {"mem0": Mem0Backend}
│   │   ├── base.py             # ABC + BackendCapabilities + Page
│   │   └── mem0.py             # mem0 REST 适配器（现有逻辑迁移至此）
│   └── web/                    # 经 importlib.resources 提供，无构建步骤
│       ├── index.html
│       ├── app.js
│       └── style.css
└── tests/
    ├── conftest.py             # fake 后端 fixture、mock mem0 服务 fixture
    ├── fake_backend.py         # 内存版 ABC 实现（参考实现）
    ├── test_config.py
    ├── test_core.py
    ├── test_server.py
    └── test_mem0_backend.py
```

运行时依赖：**零**（仅标准库）。开发依赖：`pytest`、`ruff`。
Python `>=3.10`。任何真实配置文件都不进代码库；仓库中只有加载器、引导页和文档。

## 2. 后端抽象（`backends/base.py`）

```python
@dataclass(frozen=True)
class BackendCapabilities:
    server_side_filters: bool    # 后端可原生应用 MemoryFilters
    semantic_search: bool
    create: bool
    update: bool
    delete: bool

@dataclass
class MemoryRecord:              # 规范模型；前端只见这个形状
    id: str
    content: str                 # 来自 mem0 的 `memory` 字段
    metadata: dict
    created_at: datetime | None  # 若设置则必须带时区；由适配器归一化
    updated_at: datetime | None
    user_id: str | None
    agent_id: str | None
    hash: str | None

@dataclass
class MemoryFilters:
    category: str | None = None          # 对 metadata[category_key] 做相等匹配
    category_key: str = "category"
    date_from: date | None = None        # 含边界，按本地时区解释
    date_to: date | None = None          # 含边界，至当日 23:59:59

@dataclass
class Page:
    items: list[MemoryRecord]
    total: int                    # 匹配的总记录数（当前已知的最优值）

class MemoryBackend(ABC):
    name: ClassVar[str]

    def capabilities(self) -> BackendCapabilities: ...
    def list_memories(self, *, page: int, page_size: int,
                      user_id: str | None = None,
                      filters: MemoryFilters | None = None) -> Page: ...
    def get_memory(self, mem_id: str) -> MemoryRecord: ...
    def create_memory(self, *, content: str, user_id: str | None,
                      agent_id: str | None,
                      metadata: dict | None = None) -> list[MemoryRecord]: ...
    def update_memory(self, mem_id: str, *, content: str,
                      metadata: dict) -> MemoryRecord: ...
    def delete_memory(self, mem_id: str) -> None: ...
    def search_memories(self, *, query: str, user_id: str | None,
                        limit: int = 50) -> list[MemoryRecord]: ...
```

契约细节：

- **仅当 `capabilities().server_side_filters` 为真时才会传入 filters**。由查询引擎
  （core.py）决策；适配器在其他情况下不会见到 filters。
- **时间格式归一化归适配器负责。** mem0 适配器持有现有 `_parse_mem0_time`
  逻辑（Z 后缀、无时区按 UTC）。核心层只比较带时区的 datetime。
- **错误**：适配器抛出类型化异常（`BackendError`、`NotFoundError`、`AuthError`），
  由服务层映射为 HTTP 状态码；异常消息中绝不含 API key。
- 注册表是显式字典；新增后端 = 一个类 + 一条字典记录。

## 3. 能力驱动的查询引擎（`core.py`）

`GET /api/memories` 走单一代码路径：

- **无筛选** → 直通：`backend.list_memories(page, page_size, user_id)`。
- **有筛选 + `server_side_filters`** → 透传 filters，信任后端的分页/total。
- **有筛选 + 不支持**（即今天的 mem0）→ 有界全量拉取（page_size 100，硬上限
  50 页 / 5000 条），本地过滤，本地分页并给出正确的 `total`。这统一了现有
  日期筛选路径，并修复现有 bug：类别筛选保留了未过滤的 `total`，导致页数错误。

本地日期筛选语义（沿用现有工具）：`date_from` 取本地 00:00:00 起，
`date_to` 至本地 23:59:59 止，与带时区的记录时间戳比较。

搜索：若 `capabilities().semantic_search` 为假，`/api/search` 返回
`501 {"error": "backend does not support search"}`，前端禁用搜索框并给出解释性
提示。不做假装能搜的本地降级。

## 4. 配置与首次运行引导

配置位于 `~/.memdeck/config.json`（可用 `--config PATH` 覆盖），由引导页创建，
仓库永不生成：

```json
{
  "backend": "mem0",
  "mem0": {
    "host": "https://…",
    "api_key": "…",
    "user_id": "…",
    "agent_id": "…"
  },
  "ui": { "category_key": "category" }
}
```

环境变量优先于文件：
`MEMDECK_BACKEND`、`MEMDECK_MEM0_HOST`、`MEMDECK_MEM0_API_KEY`、
`MEMDECK_MEM0_USER_ID`、`MEMDECK_MEM0_AGENT_ID`、`MEMDECK_CATEGORY_KEY`。
仅凭环境变量即可完成配置，无需任何文件。

**引导流程**（替代任何 CLI `init`）：

1. 无配置时 `memdeck` 照常启动；浏览器照常打开。
2. `GET /api/setup/status` → `{needed: true, backends: ["mem0"], prefilled:
   {host, user_id, agent_id, category_key}}`。前端渲染引导页（英文、同一视觉
   语言）：后端下拉（今天只有一项，但为动态）、host、API key、可选
   user_id / agent_id / category_key。
3. `POST /api/setup/test` —— 服务端用提交的值尝试 `list_memories(page_size=1)`；
   返回成功/错误详情。不写入任何内容。
4. `POST /api/setup/complete` —— 同样校验后**原子写入**：同目录临时文件 +
   `os.replace`，文件以 `0o600` 创建。配置热加载进运行中的服务；无需重启，
   UI 直接进入主应用。
5. 重新配置用 `memdeck --setup`（强制进入引导模式）。预填带出全部非敏感字段；
   API key **永不**回显。

**门控（安全关键）**：setup 端点接受密钥，因此**仅在未配置或 `--setup` 模式下
开放**。配置完成后即返回 `403`。否则它会成为绕过 CSRF 防护的配置覆盖后门。

启动时若配置文件权限宽于 `0600` 则告警（不阻断）。

遗留数据：hermes 时代工具的用户设置 `"category_key": "__strategy__"` 即可让
既有策略标签继续工作。代码中不携带任何 hermes 专属内容。

## 5. 服务与安全加固（`server.py`）

- `ThreadingHTTPServer`（修复慢搜索期间的队头阻塞）。
- 默认绑定 `127.0.0.1:8765`；`--host` 覆盖在文档中标注风险。
- **完全不发 CORS 头** —— 同源应用；移除 `Allow-Origin: *`。
- **DNS rebinding 防御**：`Host` 头必须是 `localhost:PORT`、`127.0.0.1:PORT`、
  `[::1]:PORT` 之一（若非默认绑定，另加字面绑定主机名）；否则 `403`。
- **CSRF 防御**（POST/PUT/DELETE）：若带 `Origin` 头则必须同源；若带
  `Sec-Fetch-Site` 则必须为 `same-origin` 或 `none`；`Content-Type` 必须为
  `application/json`。违规 → `403`。
- **密钥**：API key 仅在服务端读取；测试断言所有 JSON 响应都绝不包含它。
  `/api/config` 只暴露 `backend`、capabilities、`user_id`、`agent_id`、`host`。
- 静态资源从包资源提供，带正确的 `Content-Type` 与 `Content-Length`；无目录
  遍历（仅固定资源名）。

## 6. 前端（`web/`）

- 文件拆分（index.html / app.js / style.css）；仍是原生 JS，无构建。
- **纯英文界面**；时间戳用 `new Date(...).toLocaleString()` 跟随浏览器 locale。
- **动态分类**：筛选 chips = "All" + 已加载记录中 `metadata[category_key]`
  的去重值。配色：分类名稳定哈希映射到 8 色色板（卡片色条与标签复用）。
  删除四个硬编码中文策略及其配色。
- **XSS 修复**：所有动态插值一律过 `esc()` 辅助函数（包括列表卡片预览）；
  内联 `onclick="fn('${id}')"` 字符串拼接改为 `data-id` 属性 + 事件委托。
- `/api/config` 的能力声明驱动 UI：搜索不支持时禁用搜索框。
- 保留：液态玻璃视觉、防抖搜索（400ms、≥2 字符）、日期快捷键
  （Today / 7 days / 30 days / All）、toast、分页、创建/编辑/删除流程。

## 7. API 面（规范）

| 路由 | 方法 | 说明 |
|---|---|---|
| `/` , `/app.js`, `/style.css` | GET | 静态资源 |
| `/api/config` | GET | 后端名、能力、非敏感字段 |
| `/api/setup/status` | GET | 引导门控 + 预填（非敏感） |
| `/api/setup/test` | POST | 连接测试，不持久化 |
| `/api/setup/complete` | POST | 校验 + 原子保存（受 §4 门控） |
| `/api/memories` | GET | `page`、`page_size`、`category`、`date_from`、`date_to` |
| `/api/memories` | POST | 请求体 `{content, user_id?, agent_id?, metadata?}` |
| `/api/memories/{id}` | GET/PUT/DELETE | PUT 请求体 `{content, metadata}` |
| `/api/search` | GET | `q`；不支持时 `501` |

响应序列化 `MemoryRecord`（日期为带时区偏移的 ISO 8601）。错误形状：
`{"error": {"message": str, "detail"?: str}}`，状态映射：后端网络/5xx → `502`；
`NotFoundError` → `404`；`AuthError` → `502` 附提示（引导页的测试端点给出
可操作的详情）；非法 JSON 请求体 → `400`；未知路由 → `404`；能力不支持 →
`501`；安全违规 → `403`。

## 8. 测试与 CI

- `tests/fake_backend.py`：内存版 `MemoryBackend`（dict + 可选搜索 stub）。
  同时作为 `docs/backends.md` 引用的贡献者参考实现。
- `test_core.py`：过滤/分页计算（含本地过滤下 `total` 的正确性）、时区边界
  比较、能力分支选择。
- `test_mem0_backend.py`：mock mem0 HTTP 服务（标准库、测试内启动）驱动适配器
  —— 分页循环、时间归一化（Z 后缀、无时区、乱值）、错误映射、鉴权头。
- `test_config.py`：加载、环境变量优先级、原子保存、`0600` 权限、遗留
  `__strategy__` 键透传。
- `test_server.py`：Host 校验、Origin/`Sec-Fetch-Site`/Content-Type 强制、
  setup 门控（已配置时 `403`）、密钥不出现在任何响应、规范错误状态码。
- 前端正确性由后端测试 + 手动验证覆盖（已接受的取舍：无构建前端不引入 JS
  测试框架）。
- CI（GitHub Actions）：Python 3.10/3.11/3.12/3.13 矩阵；`ruff check`、
  `ruff format --check`、`pytest`。

## 9. 开源配套

- README：是什么/为什么、截图占位节、安装（`pipx install .`，稍后发 PyPI）、
  快速开始、配置（文件 + 环境变量表）、安全说明（保护了什么、没保护什么）、
  后端指南链接、面向 hermes 时代用户的迁移说明。
- `docs/backends.md`：ABC 走读 + fake 后端示例 + 注册表操作方法。
- `CONTRIBUTING.md`：简短（环境搭建、测试、PR 预期）。
- LICENSE 保持 MIT。

## 验收标准

1. `pipx install .` → `memdeck` 启动；首次运行出现引导页；合法的 mem0 服务端
   配置落盘 `~/.memdeck/config.json`（`0600`），无需重启即可使用主应用。
2. 设置 `category_key: "__strategy__"` 后，用户既有 hermes 记忆渲染出正确的
   动态分类 chips。
3. 全部 列表/筛选/日期/搜索/创建/编辑/删除 流程对真实 mem0 实例可用；类别
   筛选下页数正确。
4. 恶意跨源页面无法变更数据（Origin/Host/Content-Type 校验由测试验证）；列表
   渲染对恶意内容转义。
5. API key 不出现在任何响应或日志中；纯环境变量配置端到端可用。
6. Python 3.10–3.13 CI 全绿；ruff 无告警。

## 迁移（自 hermes 时代工具）

1. 运行 `memdeck`；引导页取代对 `~/.hermes/mem0.json` 的使用（旧文件原样保留；
   MemDeck 永不读取它）。
2. 在引导页中设置 `category_key: "__strategy__"`（或直接改配置文件）以沿用
   遗留策略标签。
3. 本次改造将旧 `mem0_manager.py` 从仓库根目录移除。
