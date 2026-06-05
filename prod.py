"""
生产环境模块：健康检查 + 多Key容灾 + 请求队列 + 环境变量校验。
"""
from __future__ import annotations

import os
import asyncio
import time
import threading
from collections import deque
from dotenv import load_dotenv

load_dotenv(override=True)

# ═══════════════════════ 1. 环境变量校验 ═══════════════════════

_REQUIRED_ENV = {
    "DASHSCOPE_API_KEY": "阿里云 DashScope API Key（用于 qwen 模型 + MCP 网关）",
}
_OPTIONAL_ENV = {
    "DEEPSEEK_API_KEY": "DeepSeek API Key（qwen 不可用时的 fallback）",
    "DASHSCOPE_API_KEY_BACKUP": "备用 DashScope Key（主 Key 限流时使用）",
}


def validate_env() -> dict:
    """启动时校验环境变量，返回缺失/警告列表。"""
    errors = []
    warnings = []

    for key, desc in _REQUIRED_ENV.items():
        if not os.getenv(key):
            errors.append(f"缺少 {key}：{desc}")

    for key, desc in _OPTIONAL_ENV.items():
        if not os.getenv(key):
            warnings.append(f"建议配置 {key}：{desc}")

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


# ═══════════════════════ 2. 多 Key 容灾 ═══════════════════════

class LLMFailover:
    """多 LLM Key 轮询 + fallback。

    优先级: DASHSCOPE_API_KEY → DASHSCOPE_API_KEY_BACKUP → DEEPSEEK_API_KEY
    """

    def __init__(self):
        self.keys = []
        main = os.getenv("DASHSCOPE_API_KEY")
        backup = os.getenv("DASHSCOPE_API_KEY_BACKUP")
        ds = os.getenv("DEEPSEEK_API_KEY")
        if main:
            self.keys.append(("qwen", main, "dashscope"))
        if backup:
            self.keys.append(("qwen", backup, "dashscope"))
        if ds:
            self.keys.append(("deepseek", ds, "deepseek"))

        self._idx = 0
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._cooldown_until: dict[str, float] = {}

    def get_key(self) -> tuple[str, str, str] | None:
        """获取下一个可用 Key（跳过冷却中的）。"""
        now = time.time()
        with self._lock:
            for _ in range(len(self.keys)):
                idx = self._idx % len(self.keys)
                self._idx += 1
                model, key, provider = self.keys[idx]
                if now < self._cooldown_until.get(key, 0):
                    continue
                return (model, key, provider)
        return None

    def mark_failure(self, key: str):
        """标记失败，冷却 60 秒。"""
        now = time.time()
        with self._lock:
            self._failures[key] = self._failures.get(key, 0) + 1
            cool = min(60 * (2 ** (self._failures[key] - 1)), 600)  # 60s→120s→240s→...max 600s
            self._cooldown_until[key] = now + cool

    def mark_success(self, key: str):
        """成功后重置冷却。"""
        with self._lock:
            self._failures[key] = 0
            self._cooldown_until.pop(key, None)

    @property
    def available_count(self) -> int:
        now = time.time()
        return sum(1 for _, k, _ in self.keys if now >= self._cooldown_until.get(k, 0))


_failover = LLMFailover()


def get_failover() -> LLMFailover:
    return _failover


# ═══════════════════════ 3. 请求队列 ═══════════════════════

class RequestQueue:
    """LLM 并发请求队列（令牌桶）。

    防止瞬间高并发打爆 API rate limit。
    """

    def __init__(self, max_concurrent: int = 5, max_queue: int = 20):
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._queue = deque(maxlen=max_queue)

    async def acquire(self) -> bool:
        """获取执行许可。队列满时拒绝。"""
        if len(self._queue) >= self._queue.maxlen:
            return False
        self._queue.append(time.time())
        await self._semaphore.acquire()
        return True

    def release(self):
        """释放许可。"""
        if self._queue:
            self._queue.popleft()
        self._semaphore.release()

    @property
    def waiting(self) -> int:
        return len(self._queue)


_request_queue = RequestQueue()


def get_request_queue() -> RequestQueue:
    return _request_queue


# ═══════════════════════ 4. 健康检查 ═══════════════════════

async def health_check() -> dict:
    """健康检查：LLM + Chroma + MCP 连通性。"""
    status = {"status": "ok", "checks": {}}

    # LLM
    try:
        from config import CONFIG
        llm = CONFIG.create_llm()
        await asyncio.wait_for(llm.ainvoke("OK"), timeout=10)
        status["checks"]["llm"] = "ok"
    except Exception as e:
        status["checks"]["llm"] = f"error: {e}"
        status["status"] = "degraded"

    # Chroma
    try:
        from rag.vector_store import get_knowledge_store
        store = get_knowledge_store()
        store.search("test", k=1)
        status["checks"]["chroma"] = "ok"
    except Exception as e:
        status["checks"]["chroma"] = f"error: {e}"
        status["status"] = "degraded"

    # MCP
    try:
        from mcp_client import McpClientManager
        mgr = McpClientManager()
        await asyncio.wait_for(mgr.get_tools_for("weather"), timeout=8)
        status["checks"]["mcp"] = "ok"
    except Exception as e:
        status["checks"]["mcp"] = f"error: {e}"
        status["status"] = "degraded"

    return status


# ═══════════════════════ 5. 错误页面 ═══════════════════════

ERROR_MESSAGES = {
    "rate_limited": "⏱️ 请求过于频繁，请稍后再试。",
    "budget_exceeded": "💰 今日 API 预算已用完，请明天再试。",
    "input_invalid": "⚠️ 输入内容不合规，已被拒绝。",
    "llm_unavailable": "🤖 AI 服务暂时不可用，请稍后重试。（已自动切换到备用服务）",
    "server_error": "🔧 服务器内部错误，请稍后重试或联系管理员。",
    "queue_full": "🚦 当前请求过多，请稍后再试。",
}
