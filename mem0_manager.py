"""
Mem0 Manager — 本地网页版 mem0 记忆管理工具

启动：
  python3 mem0_manager.py
  # 浏览器自动打开 http://localhost:8765

功能：
  - 浏览全部记忆（分页 + 按策略筛选）
  - 语义搜索
  - 查看详情 / 编辑内容 / 删除
  - 新增记忆
  - 浅色液态玻璃 UI
"""

import json
import os
import sys
import urllib.request
import urllib.parse
import webbrowser
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from datetime import datetime, timezone, timedelta

CONFIG_PATH = Path.home() / ".hermes" / "mem0.json"
PORT = 8765


def load_config():
    with open(CONFIG_PATH) as f:
        return json.load(f)


def mem0_api(method, path, body=None, params=None):
    """调用火山托管 mem0 API"""
    config = load_config()
    url = config["host"].rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)

    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode()), resp.status
    except urllib.error.HTTPError as e:
        err_body = e.read().decode()
        try:
            return json.loads(err_body), e.code
        except Exception:
            return {"error": err_body}, e.code


def _parse_mem0_time(ts):
    """解析 mem0 返回的时间字符串，自动处理时区。

    mem0 返回格式: '2026-08-19T06:51:16.440734Z' (UTC)
    本地无时区后缀的 ISO 字符串也兼容。
    返回带时区信息的 datetime 对象，可直接比较。
    """
    if not ts:
        return datetime.min.replace(tzinfo=timezone.utc)
    # 处理 Z 后缀 -> +00:00
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(ts)
        # 如果时间字符串没有时区信息，假定是 UTC（mem0 的行为）
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # 静默日志
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        params = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            self._send_html(INDEX_HTML)
            return

        if path == "/api/memories":
            page = int(params.get("page", [1])[0])
            page_size = int(params.get("page_size", [50])[0])
            user_id = params.get("user_id", [None])[0]
            strategy = params.get("strategy", [None])[0]
            date_from = params.get("date_from", [None])[0]  # YYYY-MM-DD
            date_to = params.get("date_to", [None])[0]      # YYYY-MM-DD

            # 如果有日期筛选，需要拉取全部后本地过滤+分页
            if date_from or date_to:
                all_items = []
                p = 1
                while True:
                    result, status = mem0_api(
                        "GET", "/v1/memories/",
                        params={"page": p, "page_size": 100, **({"user_id": user_id} if user_id else {})}
                    )
                    batch = result.get("results", [])
                    all_items.extend(batch)
                    if len(batch) < 100:
                        break
                    p += 1
                    if p > 50:  # 安全上限
                        break

                # 日期过滤（自动解析时区：mem0 返回 UTC 带 Z 后缀，转成本地时区比较）
                LOCAL_TZ = datetime.now().astimezone().tzinfo  # 系统本地时区
                filtered = all_items
                if date_from:
                    # 起始日期 00:00:00 本地时间 -> 转 UTC 去比较
                    start_local = datetime.fromisoformat(date_from).replace(
                        hour=0, minute=0, second=0, tzinfo=LOCAL_TZ
                    )
                    filtered = [m for m in filtered if _parse_mem0_time(m.get("created_at")) >= start_local]
                if date_to:
                    # 结束日期 23:59:59 本地时间
                    end_local = datetime.fromisoformat(date_to).replace(
                        hour=23, minute=59, second=59, tzinfo=LOCAL_TZ
                    )
                    filtered = [m for m in filtered if _parse_mem0_time(m.get("created_at")) <= end_local]

                # 策略过滤
                if strategy and strategy != "all":
                    filtered = [
                        m for m in filtered
                        if m.get("metadata", {}).get("__strategy__") == strategy
                    ]

                total = len(filtered)
                start = (page - 1) * page_size
                page_items = filtered[start:start + page_size]

                self._send_json({
                    "results": page_items,
                    "total": total,
                    "page": page,
                    "page_size": page_size,
                }, 200)
                return

            result, status = mem0_api(
                "GET", "/v1/memories/",
                params={"page": page, "page_size": page_size, **({"user_id": user_id} if user_id else {})}
            )
            # 本地按 strategy 过滤（API 不支持的话）
            if strategy and strategy != "all":
                result["results"] = [
                    m for m in result.get("results", [])
                    if m.get("metadata", {}).get("__strategy__") == strategy
                ]
            self._send_json(result, status)
            return

        if path == "/api/search":
            query = params.get("q", [""])[0]
            user_id = params.get("user_id", [None])[0]
            result, status = mem0_api(
                "GET", "/v1/memories/search/",
                params={"query": query, "page_size": 50, **({"user_id": user_id} if user_id else {})}
            )
            self._send_json(result, status)
            return

        if path == "/api/config":
            config = load_config()
            self._send_json({
                "user_id": config.get("user_id"),
                "agent_id": config.get("agent_id"),
                "host": config.get("host"),
            })
            return

        if path.startswith("/api/memories/"):
            mem_id = path[len("/api/memories/"):]
            result, status = mem0_api("GET", f"/v1/memories/{mem_id}")
            self._send_json(result, status)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length).decode("utf-8")) if content_length else {}

        if path == "/api/memories":
            result, status = mem0_api("POST", "/v1/memories/", body=body)
            self._send_json(result, status)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length).decode("utf-8")) if content_length else {}

        if path.startswith("/api/memories/"):
            mem_id = path[len("/api/memories/"):]
            result, status = mem0_api("PUT", f"/v1/memories/{mem_id}", body=body)
            self._send_json(result, status)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/memories/"):
            mem_id = path[len("/api/memories/"):]
            result, status = mem0_api("DELETE", f"/v1/memories/{mem_id}")
            self._send_json(result, status)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _send_html(self, html):
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


# ===== 前端 HTML =====
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Mem0 Manager — 记忆管理</title>
<style>
  :root {
    --bg: #f8f7f4;
    --fg: #1a1a2e;
    --muted: #6b7280;
    --accent: #8b5cf6;
    --accent-soft: rgba(139, 92, 246, 0.1);
    --border: rgba(0, 0, 0, 0.08);
    --card-bg: rgba(255, 255, 255, 0.7);
    --card-border: rgba(255, 255, 255, 0.8);
    --shadow-soft: 0 4px 24px rgba(0, 0, 0, 0.06);
    --shadow-glow: 0 8px 32px rgba(139, 92, 246, 0.15);

    /* 策略颜色 */
    --c-user: #ec4899;     /* 粉 — 用户偏好 */
    --c-semantic: #8b5cf6;  /* 紫 — 语义记忆 */
    --c-session: #f59e0b;   /* 琥珀 — 会话摘要 */
    --c-fact: #10b981;      /* 绿 — 事实 */
    --c-other: #6b7280;     /* 灰 — 其他 */
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: "LXGW WenKai", "霞鹜文楷", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    background: var(--bg);
    color: var(--fg);
    min-height: 100vh;
    overflow: hidden;
    position: relative;
  }

  /* 背景光球（液态玻璃衬托） */
  .orb {
    position: fixed;
    border-radius: 50%;
    filter: blur(80px);
    opacity: 0.4;
    pointer-events: none;
    z-index: 0;
  }
  .orb-1 { width: 400px; height: 400px; background: #c4b5fd; top: -100px; left: -100px; }
  .orb-2 { width: 500px; height: 500px; background: #fbcfe8; bottom: -150px; right: -100px; opacity: 0.3; }
  .orb-3 { width: 300px; height: 300px; background: #fde68a; top: 40%; left: 50%; opacity: 0.25; }
  .orb-4 { width: 250px; height: 250px; background: #a7f3d0; bottom: 20%; left: 10%; opacity: 0.3; }

  .app {
    display: grid;
    grid-template-columns: 380px 1fr;
    height: 100vh;
    position: relative;
    z-index: 1;
  }

  /* ===== 左侧面板 ===== */
  .sidebar {
    background: var(--card-bg);
    backdrop-filter: blur(20px);
    -webkit-backdrop-filter: blur(20px);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .sidebar-header {
    padding: 20px;
    border-bottom: 1px solid var(--border);
  }

  .logo {
    font-size: 20px;
    font-weight: 700;
    background: linear-gradient(135deg, #8b5cf6, #ec4899);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    background-clip: text;
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .logo-dot {
    width: 10px; height: 10px;
    border-radius: 50%;
    background: linear-gradient(135deg, #8b5cf6, #ec4899);
    box-shadow: 0 0 12px rgba(139, 92, 246, 0.5);
    -webkit-text-fill-color: initial;
  }

  .subtitle {
    font-size: 12px;
    color: var(--muted);
    margin-bottom: 16px;
  }

  .search-box {
    position: relative;
    margin-bottom: 12px;
  }
  .search-box input {
    width: 100%;
    padding: 10px 14px 10px 36px;
    border: 1px solid var(--border);
    border-radius: 10px;
    font-size: 13px;
    background: rgba(255, 255, 255, 0.8);
    font-family: inherit;
    outline: none;
    transition: all 0.2s;
  }
  .search-box input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  .search-icon {
    position: absolute;
    left: 12px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--muted);
    font-size: 14px;
  }

  .filter-row {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    margin-bottom: 12px;
  }
  .filter-chip {
    padding: 5px 12px;
    border-radius: 20px;
    font-size: 12px;
    cursor: pointer;
    border: 1px solid var(--border);
    background: rgba(255, 255, 255, 0.6);
    transition: all 0.2s;
    user-select: none;
  }
  .filter-chip:hover { background: rgba(255, 255, 255, 0.9); }
  .filter-chip.active {
    background: var(--accent);
    color: white;
    border-color: var(--accent);
  }

  .stats {
    display: flex;
    gap: 12px;
    font-size: 11px;
    color: var(--muted);
    padding-top: 8px;
    border-top: 1px solid var(--border);
  }
  .stat-item strong { color: var(--fg); font-size: 13px; }

  /* 日期筛选 */
  .date-filter {
    margin-bottom: 12px;
    padding-top: 12px;
    border-top: 1px solid var(--border);
  }
  .date-row {
    display: flex;
    align-items: flex-end;
    gap: 6px;
    margin-bottom: 8px;
  }
  .date-item { flex: 1; }
  .date-item label {
    display: block;
    font-size: 11px;
    color: var(--muted);
    margin-bottom: 4px;
    font-weight: 500;
  }
  .date-item input[type="date"] {
    width: 100%;
    padding: 6px 8px;
    border: 1px solid var(--border);
    border-radius: 8px;
    font-size: 12px;
    font-family: inherit;
    background: rgba(255,255,255,0.8);
    outline: none;
    color: var(--fg);
  }
  .date-item input[type="date"]:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .date-sep {
    color: var(--muted);
    font-size: 12px;
    padding-bottom: 6px;
  }
  .date-clear {
    width: 24px;
    height: 24px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: rgba(255,255,255,0.6);
    cursor: pointer;
    font-size: 11px;
    color: var(--muted);
    padding-bottom: 0;
    margin-bottom: 1px;
  }
  .date-clear:hover:not(:disabled) {
    background: #fef2f2;
    color: #ef4444;
    border-color: #ef4444;
  }
  .date-clear:disabled {
    opacity: 0.3;
    cursor: not-allowed;
  }
  .date-quick {
    display: flex;
    gap: 4px;
  }
  .quick-btn {
    flex: 1;
    text-align: center;
    padding: 4px 8px;
    font-size: 11px;
    border-radius: 6px;
    cursor: pointer;
    background: rgba(255,255,255,0.5);
    border: 1px solid var(--border);
    color: var(--muted);
    transition: all 0.2s;
    user-select: none;
  }
  .quick-btn:hover {
    background: white;
    color: var(--accent);
    border-color: var(--accent);
  }
  .quick-btn.active {
    background: var(--accent);
    color: white;
    border-color: var(--accent);
  }

  /* 记忆列表 */
  .memory-list {
    flex: 1;
    overflow-y: auto;
    padding: 12px;
  }

  .memory-card {
    padding: 12px;
    border-radius: 12px;
    margin-bottom: 8px;
    cursor: pointer;
    transition: all 0.2s;
    background: rgba(255, 255, 255, 0.6);
    border: 1px solid transparent;
    position: relative;
    overflow: hidden;
  }
  .memory-card::before {
    content: '';
    position: absolute;
    left: 0;
    top: 0;
    bottom: 0;
    width: 3px;
    background: var(--c-other);
  }
  .memory-card[data-strategy="用户偏好"]::before { background: var(--c-user); }
  .memory-card[data-strategy="语义记忆"]::before { background: var(--c-semantic); }
  .memory-card[data-strategy="会话摘要"]::before { background: var(--c-session); }
  .memory-card[data-strategy="事实"]::before { background: var(--c-fact); }

  .memory-card:hover {
    background: rgba(255, 255, 255, 0.9);
    transform: translateX(2px);
    box-shadow: var(--shadow-soft);
  }
  .memory-card.active {
    background: white;
    border-color: var(--accent);
    box-shadow: var(--shadow-glow);
  }

  .memory-card-title {
    font-size: 13px;
    font-weight: 600;
    line-height: 1.5;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    margin-bottom: 6px;
  }

  .memory-card-meta {
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 11px;
    color: var(--muted);
  }

  .strategy-tag {
    padding: 2px 8px;
    border-radius: 10px;
    font-size: 10px;
    font-weight: 500;
  }
  .strategy-tag.user { background: rgba(236, 72, 153, 0.12); color: var(--c-user); }
  .strategy-tag.semantic { background: rgba(139, 92, 246, 0.12); color: var(--c-semantic); }
  .strategy-tag.session { background: rgba(245, 158, 11, 0.12); color: var(--c-session); }
  .strategy-tag.fact { background: rgba(16, 185, 129, 0.12); color: var(--c-fact); }
  .strategy-tag.other { background: rgba(107, 114, 128, 0.12); color: var(--c-other); }

  /* 分页 */
  .pagination {
    padding: 12px 20px;
    border-top: 1px solid var(--border);
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 12px;
    color: var(--muted);
  }
  .pagination button {
    padding: 6px 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: white;
    cursor: pointer;
    font-size: 12px;
    font-family: inherit;
    transition: all 0.2s;
  }
  .pagination button:hover:not(:disabled) {
    border-color: var(--accent);
    color: var(--accent);
  }
  .pagination button:disabled {
    opacity: 0.4;
    cursor: not-allowed;
  }

  /* ===== 右侧详情面板 ===== */
  .detail {
    display: flex;
    flex-direction: column;
    overflow: hidden;
    padding: 24px 32px;
    overflow-y: auto;
  }

  .detail-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 24px;
  }

  .detail-title-area { flex: 1; }

  .detail-strategy {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 12px;
    font-size: 12px;
    font-weight: 500;
    margin-bottom: 8px;
  }

  .detail-label {
    font-size: 12px;
    color: var(--muted);
    margin-bottom: 4px;
    font-weight: 500;
  }

  .detail-actions {
    display: flex;
    gap: 8px;
  }

  .btn {
    padding: 8px 16px;
    border-radius: 10px;
    font-size: 13px;
    cursor: pointer;
    border: 1px solid var(--border);
    background: white;
    font-family: inherit;
    transition: all 0.2s;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .btn:hover { border-color: var(--accent); color: var(--accent); }
  .btn-primary {
    background: linear-gradient(135deg, #8b5cf6, #7c3aed);
    color: white;
    border-color: transparent;
    box-shadow: 0 4px 12px rgba(139, 92, 246, 0.3);
  }
  .btn-primary:hover { color: white; opacity: 0.9; transform: translateY(-1px); }
  .btn-danger { color: #ef4444; border-color: rgba(239, 68, 68, 0.3); }
  .btn-danger:hover { background: #fef2f2; border-color: #ef4444; color: #ef4444; }

  /* 表单区 */
  .form-group {
    margin-bottom: 20px;
  }
  .form-group label {
    display: block;
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
    margin-bottom: 6px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
  }

  textarea, input[type="text"] {
    width: 100%;
    padding: 12px 14px;
    border: 1px solid var(--border);
    border-radius: 10px;
    font-size: 14px;
    font-family: inherit;
    background: rgba(255, 255, 255, 0.8);
    outline: none;
    transition: all 0.2s;
    line-height: 1.6;
  }
  textarea { resize: vertical; min-height: 200px; }
  textarea:focus, input[type="text"]:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }

  .meta-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 16px;
    margin-bottom: 20px;
  }

  .meta-card {
    padding: 14px;
    background: rgba(255, 255, 255, 0.6);
    border: 1px solid var(--border);
    border-radius: 12px;
  }
  .meta-card .meta-label {
    font-size: 11px;
    color: var(--muted);
    margin-bottom: 4px;
  }
  .meta-card .meta-value {
    font-size: 13px;
    font-weight: 500;
    word-break: break-all;
  }

  /* 空状态 */
  .empty-state {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    color: var(--muted);
  }
  .empty-icon {
    font-size: 48px;
    margin-bottom: 16px;
    opacity: 0.5;
  }
  .empty-text { font-size: 14px; }

  /* 加载 */
  .loading {
    text-align: center;
    padding: 40px;
    color: var(--muted);
    font-size: 13px;
  }
  .spinner {
    display: inline-block;
    width: 20px;
    height: 20px;
    border: 2px solid var(--border);
    border-top-color: var(--accent);
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
    margin-right: 8px;
    vertical-align: middle;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  /* Toast */
  .toast {
    position: fixed;
    top: 20px;
    right: 20px;
    padding: 12px 20px;
    border-radius: 10px;
    background: white;
    box-shadow: 0 4px 20px rgba(0,0,0,0.15);
    font-size: 13px;
    z-index: 1000;
    transform: translateX(120%);
    transition: transform 0.3s ease;
  }
  .toast.show { transform: translateX(0); }
  .toast.success { border-left: 3px solid #10b981; }
  .toast.error { border-left: 3px solid #ef4444; }

  /* 滚动条美化 */
  ::-webkit-scrollbar { width: 6px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb {
    background: rgba(0,0,0,0.15);
    border-radius: 3px;
  }
  ::-webkit-scrollbar-thumb:hover { background: rgba(0,0,0,0.25); }
</style>
</head>
<body>
  <div class="orb orb-1"></div>
  <div class="orb orb-2"></div>
  <div class="orb orb-3"></div>
  <div class="orb orb-4"></div>

  <div class="app">
    <!-- 左侧列表 -->
    <div class="sidebar">
      <div class="sidebar-header">
        <div class="logo"><span class="logo-dot"></span>Mem0 Manager</div>
        <div class="subtitle">你的记忆，你来管理</div>

        <div class="search-box">
          <span class="search-icon">🔍</span>
          <input type="text" id="searchInput" placeholder="语义搜索记忆..." />
        </div>

        <div class="filter-row" id="filterRow">
          <span class="filter-chip active" data-strategy="all">全部</span>
          <span class="filter-chip" data-strategy="用户偏好">用户偏好</span>
          <span class="filter-chip" data-strategy="语义记忆">语义记忆</span>
          <span class="filter-chip" data-strategy="会话摘要">会话摘要</span>
        </div>

        <div class="date-filter">
          <div class="date-row">
            <div class="date-item">
              <label>起始</label>
              <input type="date" id="dateFrom" />
            </div>
            <div class="date-sep">→</div>
            <div class="date-item">
              <label>结束</label>
              <input type="date" id="dateTo" />
            </div>
            <button class="date-clear" id="dateClearBtn" title="清除日期" disabled>✕</button>
          </div>
          <div class="date-quick">
            <span class="quick-btn" onclick="quickDate('today')">今天</span>
            <span class="quick-btn" onclick="quickDate('week')">近7天</span>
            <span class="quick-btn" onclick="quickDate('month')">近30天</span>
            <span class="quick-btn" onclick="quickDate('all')">全部</span>
          </div>
        </div>

        <div class="stats">
          <div class="stat-item">
            <div>总数</div>
            <strong id="totalCount">--</strong>
          </div>
          <div class="stat-item">
            <div>当前页</div>
            <strong id="pageInfo">-/-</strong>
          </div>
        </div>
      </div>

      <div class="memory-list" id="memoryList">
        <div class="loading"><span class="spinner"></span>加载中...</div>
      </div>

      <div class="pagination">
        <button id="prevBtn" onclick="prevPage()" disabled>← 上一页</button>
        <span id="pageLabel">第 1 页</span>
        <button id="nextBtn" onclick="nextPage()">下一页 →</button>
      </div>
    </div>

    <!-- 右侧详情 -->
    <div class="detail" id="detailPanel">
      <div class="empty-state">
        <div class="empty-icon">💭</div>
        <div class="empty-text">选择一条记忆查看详情<br>或点击右上角新建</div>
      </div>
    </div>
  </div>

  <div class="toast" id="toast"></div>

<script>
let currentPage = 1;
let totalPages = 1;
let currentFilter = 'all';
let currentMemories = [];
let selectedId = null;
let searchMode = false;
let searchTimer = null;
let config = {};
let dateFrom = '';
let dateTo = '';
let activeQuickDate = 'all';

// 启动
async function init() {
  try {
    const res = await fetch('/api/config');
    config = await res.json();
  } catch(e) {}
  loadMemories();

  // 搜索防抖
  document.getElementById('searchInput').addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      const q = e.target.value.trim();
      if (q.length >= 2) {
        searchMode = true;
        doSearch(q);
      } else {
        searchMode = false;
        currentPage = 1;
        loadMemories();
      }
    }, 400);
  });

  // 筛选
  document.querySelectorAll('.filter-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('.filter-chip').forEach(c => c.classList.remove('active'));
      chip.classList.add('active');
      currentFilter = chip.dataset.strategy;
      currentPage = 1;
      loadMemories();
    });
  });

  // 日期选择
  document.getElementById('dateFrom').addEventListener('change', (e) => {
    dateFrom = e.target.value;
    updateDateClearBtn();
    currentPage = 1;
    loadMemories();
  });
  document.getElementById('dateTo').addEventListener('change', (e) => {
    dateTo = e.target.value;
    updateDateClearBtn();
    currentPage = 1;
    loadMemories();
  });
  document.getElementById('dateClearBtn').addEventListener('click', () => {
    dateFrom = '';
    dateTo = '';
    document.getElementById('dateFrom').value = '';
    document.getElementById('dateTo').value = '';
    activeQuickDate = 'all';
    updateQuickDateActive();
    updateDateClearBtn();
    currentPage = 1;
    loadMemories();
  });
}

function updateDateClearBtn() {
  document.getElementById('dateClearBtn').disabled = !dateFrom && !dateTo;
}

function updateQuickDateActive() {
  document.querySelectorAll('.quick-btn').forEach(b => b.classList.remove('active'));
}

function quickDate(range) {
  const today = new Date();
  // 用本地日期，不用 toISOString（它会转成 UTC 导致日期偏移）
  const fmt = (d) => {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  };
  activeQuickDate = range;

  if (range === 'today') {
    dateFrom = fmt(today);
    dateTo = fmt(today);
  } else if (range === 'week') {
    const d = new Date();
    d.setDate(d.getDate() - 6);
    dateFrom = fmt(d);
    dateTo = fmt(today);
  } else if (range === 'month') {
    const d = new Date();
    d.setDate(d.getDate() - 29);
    dateFrom = fmt(d);
    dateTo = fmt(today);
  } else if (range === 'all') {
    dateFrom = '';
    dateTo = '';
  }

  document.getElementById('dateFrom').value = dateFrom;
  document.getElementById('dateTo').value = dateTo;
  updateDateClearBtn();
  updateQuickDateActive();
  event.target.classList.add('active');
  currentPage = 1;
  loadMemories();
}

function strategyClass(strategy) {
  if (!strategy) return 'other';
  if (strategy.includes('用户偏好')) return 'user';
  if (strategy.includes('语义')) return 'semantic';
  if (strategy.includes('会话')) return 'session';
  if (strategy.includes('事实')) return 'fact';
  return 'other';
}

function fmtTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return d.toLocaleDateString('zh-CN', { month: '2-digit', day: '2-digit' }) + ' ' +
    d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
}

async function loadMemories() {
  const listEl = document.getElementById('memoryList');
  listEl.innerHTML = '<div class="loading"><span class="spinner"></span>加载中...</div>';

  try {
    const params = new URLSearchParams({
      page: currentPage,
      page_size: 50,
      strategy: currentFilter,
    });
    if (config.user_id) params.set('user_id', config.user_id);
    if (dateFrom) params.set('date_from', dateFrom);
    if (dateTo) params.set('date_to', dateTo);

    const res = await fetch('/api/memories?' + params);
    const data = await res.json();

    currentMemories = data.results || [];
    const total = data.total || currentMemories.length;
    totalPages = Math.ceil(total / 50) || 1;

    renderList();
    updatePagination(total);
  } catch (e) {
    listEl.innerHTML = '<div class="loading" style="color:#ef4444">加载失败：' + e.message + '</div>';
  }
}

async function doSearch(q) {
  const listEl = document.getElementById('memoryList');
  listEl.innerHTML = '<div class="loading"><span class="spinner"></span>搜索中...</div>';

  try {
    const params = new URLSearchParams({ q });
    if (config.user_id) params.set('user_id', config.user_id);

    const res = await fetch('/api/search?' + params);
    const data = await res.json();

    currentMemories = data.results || [];
    totalPages = 1;
    currentPage = 1;

    // 搜索结果也按筛选过滤
    if (currentFilter !== 'all') {
      currentMemories = currentMemories.filter(m =>
        m.metadata?.__strategy__ === currentFilter
      );
    }

    renderList();
    updatePagination(currentMemories.length);
  } catch (e) {
    listEl.innerHTML = '<div class="loading" style="color:#ef4444">搜索失败</div>';
  }
}

function renderList() {
  const listEl = document.getElementById('memoryList');
  if (currentMemories.length === 0) {
    listEl.innerHTML = '<div class="empty-state" style="padding:40px"><div class="empty-icon">📭</div><div class="empty-text">没有找到记忆</div></div>';
    return;
  }

  listEl.innerHTML = currentMemories.map(m => {
    const strategy = m.metadata?.__strategy__ || '其他';
    const sClass = strategyClass(strategy);
    const isActive = m.id === selectedId ? 'active' : '';
    const preview = m.memory.replace(/\n/g, ' ').slice(0, 80);
    return `
      <div class="memory-card ${isActive}" data-id="${m.id}" data-strategy="${strategy}" onclick="selectMemory('${m.id}')">
        <div class="memory-card-title">${preview}</div>
        <div class="memory-card-meta">
          <span class="strategy-tag ${sClass}">${strategy}</span>
          <span>${fmtTime(m.created_at)}</span>
        </div>
      </div>
    `;
  }).join('');
}

function updatePagination(total) {
  document.getElementById('totalCount').textContent = total;
  document.getElementById('pageInfo').textContent = searchMode ? '搜索' : `${currentPage}/${totalPages}`;
  document.getElementById('pageLabel').textContent = searchMode ? '搜索结果' : `第 ${currentPage} 页`;
  document.getElementById('prevBtn').disabled = currentPage <= 1 || searchMode;
  document.getElementById('nextBtn').disabled = currentPage >= totalPages || searchMode;
}

function prevPage() {
  if (currentPage > 1) { currentPage--; loadMemories(); }
}
function nextPage() {
  if (currentPage < totalPages) { currentPage++; loadMemories(); }
}

async function selectMemory(id) {
  selectedId = id;
  renderList(); // 高亮

  const detail = document.getElementById('detailPanel');
  detail.innerHTML = '<div class="loading"><span class="spinner"></span>加载详情...</div>';

  try {
    const res = await fetch(`/api/memories/${id}`);
    const mem = await res.json();
    renderDetail(mem);
  } catch (e) {
    detail.innerHTML = '<div class="loading" style="color:#ef4444">加载失败</div>';
  }
}

function renderDetail(mem) {
  const detail = document.getElementById('detailPanel');
  const strategy = mem.metadata?.__strategy__ || '其他';
  const sClass = strategyClass(strategy);

  detail.innerHTML = `
    <div class="detail-header">
      <div class="detail-title-area">
        <span class="detail-strategy strategy-tag ${sClass}">${strategy}</span>
        <div class="detail-label">记忆内容</div>
      </div>
      <div class="detail-actions">
        <button class="btn btn-danger" onclick="deleteMemory('${mem.id}')">🗑 删除</button>
        <button class="btn btn-primary" onclick="saveMemory('${mem.id}')">💾 保存</button>
      </div>
    </div>

    <div class="form-group">
      <label for="memContent">内容</label>
      <textarea id="memContent">${escapeHtml(mem.memory || '')}</textarea>
    </div>

    <div class="detail-label" style="margin-bottom:10px">元数据</div>
    <div class="meta-grid">
      <div class="meta-card">
        <div class="meta-label">记忆 ID</div>
        <div class="meta-value">${mem.id || '-'}</div>
      </div>
      <div class="meta-card">
        <div class="meta-label">哈希</div>
        <div class="meta-value">${mem.hash || '-'}</div>
      </div>
      <div class="meta-card">
        <div class="meta-label">创建时间</div>
        <div class="meta-value">${fmtTime(mem.created_at)}</div>
      </div>
      <div class="meta-card">
        <div class="meta-label">更新时间</div>
        <div class="meta-value">${fmtTime(mem.updated_at)}</div>
      </div>
      <div class="meta-card">
        <div class="meta-label">User ID</div>
        <div class="meta-value">${mem.user_id || '-'}</div>
      </div>
      <div class="meta-card">
        <div class="meta-label">Agent ID</div>
        <div class="meta-value">${mem.agent_id || '-'}</div>
      </div>
    </div>

    <div class="form-group">
      <label>Metadata (JSON)</label>
      <textarea id="memMetadata" style="min-height:120px; font-family: monospace; font-size:12px;">${escapeHtml(JSON.stringify(mem.metadata || {}, null, 2))}</textarea>
    </div>
  `;
}

async function saveMemory(id) {
  const content = document.getElementById('memContent').value;
  let metadata;
  try {
    metadata = JSON.parse(document.getElementById('memMetadata').value);
  } catch (e) {
    showToast('Metadata 不是合法 JSON', 'error');
    return;
  }

  try {
    const res = await fetch(`/api/memories/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ memory: content, metadata }),
    });
    if (res.ok) {
      showToast('已保存', 'success');
      loadMemories();
    } else {
      showToast('保存失败', 'error');
    }
  } catch (e) {
    showToast('保存失败：' + e.message, 'error');
  }
}

async function deleteMemory(id) {
  if (!confirm('确定删除这条记忆？此操作不可撤销。')) return;
  try {
    const res = await fetch(`/api/memories/${id}`, { method: 'DELETE' });
    if (res.ok) {
      showToast('已删除', 'success');
      selectedId = null;
      document.getElementById('detailPanel').innerHTML =
        '<div class="empty-state"><div class="empty-icon">💭</div><div class="empty-text">选择一条记忆查看详情</div></div>';
      loadMemories();
    } else {
      showToast('删除失败', 'error');
    }
  } catch (e) {
    showToast('删除失败：' + e.message, 'error');
  }
}

function showNewMemory() {
  selectedId = null;
  const detail = document.getElementById('detailPanel');
  detail.innerHTML = `
    <div class="detail-header">
      <div class="detail-title-area">
        <span class="detail-strategy strategy-tag other" style="background:rgba(139,92,246,0.12);color:#8b5cf6">✨ 新建</span>
        <div class="detail-label">创建新记忆</div>
      </div>
      <div class="detail-actions">
        <button class="btn btn-primary" onclick="createMemory()">➕ 创建</button>
      </div>
    </div>

    <div class="form-group">
      <label for="newContent">记忆内容</label>
      <textarea id="newContent" placeholder="输入记忆内容..."></textarea>
    </div>

    <div class="meta-grid">
      <div class="meta-card">
        <div class="meta-label">User ID</div>
        <input type="text" id="newUserId" value="${config.user_id || ''}" style="font-size:12px;padding:6px 8px;">
      </div>
      <div class="meta-card">
        <div class="meta-label">Agent ID</div>
        <input type="text" id="newAgentId" value="${config.agent_id || ''}" style="font-size:12px;padding:6px 8px;">
      </div>
    </div>
  `;
}

async function createMemory() {
  const content = document.getElementById('newContent').value.trim();
  if (!content) { showToast('内容不能为空', 'error'); return; }

  const body = { messages: [{ role: 'user', content: content }] };
  const uid = document.getElementById('newUserId')?.value;
  const aid = document.getElementById('newAgentId')?.value;
  if (uid) body.user_id = uid;
  if (aid) body.agent_id = aid;

  try {
    const res = await fetch('/api/memories', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.ok) {
      showToast('创建成功', 'success');
      currentPage = 1;
      loadMemories();
    } else {
      showToast('创建失败', 'error');
    }
  } catch (e) {
    showToast('创建失败：' + e.message, 'error');
  }
}

function showToast(msg, type = 'success') {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'toast show ' + type;
  setTimeout(() => t.classList.remove('show'), 2500);
}

function escapeHtml(s) {
  const div = document.createElement('div');
  div.textContent = s;
  return div.innerHTML;
}

// 在 header 加个新建按钮
document.addEventListener('DOMContentLoaded', () => {
  init();
  // 给 sidebar-header 追加新建按钮
  const header = document.querySelector('.sidebar-header');
  const btn = document.createElement('button');
  btn.className = 'btn btn-primary';
  btn.style.cssText = 'width:100%; justify-content:center; margin-bottom:12px;';
  btn.innerHTML = '➕ 新建记忆';
  btn.onclick = showNewMemory;
  header.insertBefore(btn, header.querySelector('.search-box'));
});
</script>
</body>
</html>
"""


def main():
    print("🚀 启动 Mem0 Manager...")
    print(f"   地址: http://localhost:{PORT}")
    print(f"   配置: {CONFIG_PATH}")
    print("   按 Ctrl+C 停止\n")

    server = HTTPServer(("127.0.0.1", PORT), Handler)

    # 延迟打开浏览器
    def open_browser():
        import time
        time.sleep(0.5)
        webbrowser.open(f"http://localhost:{PORT}")

    threading.Thread(target=open_browser, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 已停止")
        server.server_close()


if __name__ == "__main__":
    main()
