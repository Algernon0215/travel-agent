"""
智能旅行助手 —— 入口。

用法:
    python Agent.py                    # 流式输出（默认）
    python Agent.py --no-stream        # 非流式输出
    python Agent.py --fast             # 快速模式（并行预取+单次合成，约 3-5s）
    python Agent.py --fast --no-stream # 快速+非流式
"""
import asyncio
import sys

# 修复 Windows 终端 GBK 编码无法输出 emoji 的问题
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from config import CONFIG
from agents.planner import TripPlanner
from render import format_plan_cli


# ==================== 演示 ====================

async def demo_fast(planner: TripPlanner, user_input: str):
    """快速模式 —— 并行预取 + 流式合成"""
    import time
    print("=" * 60)
    print(f"⚡ 快速模式（流式）: {user_input}")
    print("=" * 60)

    buffer = ""
    t0 = time.time()
    first_token = None
    async for token in planner.plan_fast_stream(user_input):
        if first_token is None:
            first_token = time.time() - t0
        print(token, end="", flush=True)
        buffer += token

    elapsed = time.time() - t0
    print()
    print("=" * 60)

    # 格式化渲染
    formatted = format_plan_cli(buffer)
    if formatted:
        print(formatted)

    print(f"⚡ 快速模式完成 | 首token: {first_token:.1f}s | 总耗时: {elapsed:.1f}s")


async def demo_stream(planner: TripPlanner, user_input: str, thread_id: str = "cli-default"):
    """流式输出演示 —— 实时打印 token，结束后渲染格式化计划"""
    print("=" * 60)
    print(f"🚀 正在为您规划旅行...\n输入: {user_input}\n")
    print("=" * 60)

    buffer = ""
    async for token in planner.stream(user_input, thread_id=thread_id):
        print(token, end="", flush=True)
        buffer += token

    # 格式化渲染
    formatted = format_plan_cli(buffer)
    if formatted:
        print(formatted)

    print("=" * 60)
    print("✅ 旅行计划生成完毕")


async def demo_invoke(planner: TripPlanner, user_input: str):
    """非流式输出演示"""
    print("=" * 60)
    print(f"🚀 正在为您规划旅行...\n输入: {user_input}\n")
    print("=" * 60)

    result = await planner.invoke(user_input)
    formatted = format_plan_cli(result)
    if formatted:
        print(formatted)
    else:
        print(result)

    print("=" * 60)
    print("✅ 旅行计划生成完毕")


async def main():
    fast_mode = "--fast" in sys.argv
    no_stream = "--no-stream" in sys.argv

    llm = CONFIG.create_llm()
    planner = TripPlanner(llm)

    if fast_mode:
        await planner.build()  # 快速模式不需要 checkpointer
    else:
        checkpointer = CONFIG.create_checkpointer()
        await planner.build(checkpointer)

    user_input = "长沙3日游，2026年5月21日-2026年5月23日，喜欢自然风光和历史文化，中等预算，住五一广场"

    if fast_mode:
        await demo_fast(planner, user_input)
    elif no_stream:
        await demo_invoke(planner, user_input)
    else:
        await demo_stream(planner, user_input)


if __name__ == "__main__":
    asyncio.run(main())
