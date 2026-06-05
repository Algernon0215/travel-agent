"""
生产监控模块：结构化日志 + Token 计数 + 日预算控制
"""
from __future__ import annotations

import time
import uuid
import logging
import structlog

# ═══════════════════════ 结构化日志 ═══════════════════════

structlog.configure(
    processors=[
        structlog.stdlib.add_log_level,
        structlog.dev.ConsoleRenderer(colors=False),
    ],
    wrapper_class=structlog.stdlib.BoundLogger,
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger()


def log_llm_call(model: str, duration_ms: float, input_tokens: int, output_tokens: int, success: bool):
    """记录 LLM 调用。"""
    logger.info(
        "llm_call",
        model=model,
        duration_ms=round(duration_ms, 1),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        success=success,
    )


def log_mcp_call(tool_name: str, duration_ms: float, success: bool, error: str = ""):
    """记录 MCP 工具调用。"""
    logger.info(
        "mcp_call",
        tool=tool_name,
        duration_ms=round(duration_ms, 1),
        success=success,
        error=error[:100] if error else "",
    )


def log_agent_step(agent_name: str, step: str, duration_ms: float = 0):
    """记录 Agent 执行步骤。"""
    logger.info(
        "agent_step",
        agent=agent_name,
        step=step,
        duration_ms=round(duration_ms, 1),
    )


# ═══════════════════════ Token 计数器 ═══════════════════════

class TokenCounter:
    """跟踪当前会话的 Token 消耗和预算。

    价格参考（DashScope 2025）:
      - qwen-turbo:   输入 ¥0.3/百万 tokens, 输出 ¥0.6/百万 tokens
      - qwen-plus:    输入 ¥0.8/百万 tokens, 输出 ¥2/百万 tokens
      - qwen3-max:    输入 ¥2/百万 tokens,   输出 ¥6/百万 tokens
    """

    PRICES = {
        "qwen-turbo":  (0.3, 0.6),
        "qwen-plus":   (0.8, 2.0),
        "qwen-max":    (2.0, 6.0),
        "qwen3-max":   (2.0, 6.0),
    }

    def __init__(self, daily_budget_yuan: float = 10.0):
        self.daily_budget = daily_budget_yuan
        self.input_tokens = 0
        self.output_tokens = 0
        self.call_count = 0
        self.total_cost = 0.0
        self.trace_id = uuid.uuid4().hex[:12]

    def record(self, model: str, input_tokens: int, output_tokens: int):
        """记录一次 LLM 调用的 Token 消耗。"""
        in_price, out_price = self.PRICES.get(model, (2.0, 6.0))
        cost = (input_tokens / 1_000_000) * in_price + (output_tokens / 1_000_000) * out_price

        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.call_count += 1
        self.total_cost += cost

    def within_budget(self) -> bool:
        """检查是否仍在日预算内。"""
        return self.total_cost < self.daily_budget

    def summary(self) -> str:
        """生成可读摘要。"""
        return (
            f"trace={self.trace_id} | "
            f"calls={self.call_count} | "
            f"tokens={self.input_tokens}+{self.output_tokens} | "
            f"cost=¥{self.total_cost:.4f} | "
            f"budget=¥{self.daily_budget} ({self.total_cost / self.daily_budget * 100:.0f}%)"
        )


# 会话级计数器（每个浏览器 Tab 独立）
_session_counters: dict[str, TokenCounter] = {}


def get_counter(session_id: str) -> TokenCounter:
    if session_id not in _session_counters:
        _session_counters[session_id] = TokenCounter()
    return _session_counters[session_id]
