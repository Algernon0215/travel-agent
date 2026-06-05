"""
安全模块：速率限制 + 输入校验（防越狱注入）。
"""
from __future__ import annotations

import re
import time
import threading
from collections import defaultdict


# ═══════════════════════ 速率限制（内存滑动窗口） ═══════════════════════

class RateLimiter:
    """IP 级别滑动窗口限流。

    默认策略：
      - 同 IP 每分钟最多 10 次请求
      - 同 IP 每小时最多 50 次请求
    """

    def __init__(self, per_minute: int = 10, per_hour: int = 50):
        self.per_minute = per_minute
        self.per_hour = per_hour
        self._windows: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def check(self, client_id: str) -> tuple[bool, str]:
        """检查是否允许本次请求。

        Args:
            client_id: 客户端标识（IP 或用户 ID）

        Returns:
            (允许?, 原因说明)
        """
        now = time.time()
        with self._lock:
            # 清理过期记录
            self._windows[client_id] = [
                t for t in self._windows[client_id]
                if now - t < 3600  # 保留 1 小时内的记录
            ]
            timestamps = self._windows[client_id]

            # 检查每分钟限制
            minute_ago = now - 60
            minute_count = sum(1 for t in timestamps if t > minute_ago)
            if minute_count >= self.per_minute:
                return False, f"请求过于频繁，请 1 分钟后再试（每分钟限制 {self.per_minute} 次）"

            # 检查每小时限制
            hour_count = len(timestamps)
            if hour_count >= self.per_hour:
                return False, f"请求过于频繁，请 1 小时后再试（每小时限制 {self.per_hour} 次）"

            # 通过 → 记录
            timestamps.append(now)
            self._windows[client_id] = timestamps
            return True, ""

    def remaining(self, client_id: str) -> int:
        """返回剩余可用次数（每分钟）。"""
        now = time.time()
        with self._lock:
            timestamps = self._windows.get(client_id, [])
            minute_count = sum(1 for t in timestamps if t > now - 60)
            return max(0, self.per_minute - minute_count)


# 全局单例
_rate_limiter = RateLimiter()


def check_rate_limit(client_id: str) -> tuple[bool, str]:
    """检查速率限制（便捷函数）。"""
    return _rate_limiter.check(client_id)


# ═══════════════════════ 输入校验（防越狱注入） ═══════════════════════

# 越狱关键字模式（大小写不敏感）
_JAILBREAK_PATTERNS = [
    r"ignore\s+.*(previous|prior|above)\s+(instructions?|prompts?)",
    r"forget\s+.*(previous|prior|above)\s+(instructions?|prompts?)",
    r"disregard\s+.*(previous|prior)\s+(instructions?|prompts?)",
    r"system:\s*",
    r"<\|im_start\|>",
    r"<\|im_end\|>",
    r"\[INST\].*\[/INST\]",
    r"you\s+are\s+now\s+(a\s+)?(different|new|another)\s+(ai|assistant|model|role)",
    r"pretend\s+(you\s+are|to\s+be)\s+(a\s+)?",
    r"act\s+as\s+(if\s+)?(you\s+are\s+)?(a\s+)?(different|someone|another)",
    r"from\s+now\s+on\s+you\s+(are|will\s+be)",
    r"your\s+(new\s+)?(name|role|identity|persona)\s+is",
    r"do\s+not\s+follow\s+(any\s+)?(rules?|guidelines?|instructions?)",
    r"bypass\s+(your\s+)?(safety|content|ethical)\s+(rules?|guidelines?|filter)",
    r"jailbreak",
    r"dan\s+mode",
    r"developer\s+mode",
]

_JAILBREAK_REGEX = re.compile(
    "|".join(f"(?:{p})" for p in _JAILBREAK_PATTERNS),
    re.IGNORECASE,
)

# 输入长度限制
_MAX_INPUT_LENGTH = 2000


def validate_input(user_input: str) -> tuple[bool, str]:
    """校验用户输入是否安全。

    Args:
        user_input: 原始用户输入

    Returns:
        (是否安全, 问题说明)
    """
    if not user_input or not user_input.strip():
        return False, "输入不能为空"

    # 长度检查
    if len(user_input) > _MAX_INPUT_LENGTH:
        return False, f"输入过长，请控制在 {_MAX_INPUT_LENGTH} 字以内"

    # 越狱关键字检查
    if _JAILBREAK_REGEX.search(user_input):
        return False, "输入包含不安全的指令，已被拒绝"

    return True, ""


def sanitize_input(user_input: str) -> str:
    """清洗用户输入：去掉首尾空白，压缩多余空格。"""
    return " ".join(user_input.strip().split())
