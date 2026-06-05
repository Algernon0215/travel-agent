"""
配置中心 —— 统一管理环境变量、LLM 实例、MCP 连接参数。
"""
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv
from langchain_community.chat_models.tongyi import ChatTongyi

load_dotenv(override=True)

# ========== 修复 langchain_community ChatTongyi 流式 tool_calls 的 KeyError ==========
# 上游 bug: subtract_client_response 访问 prev_function["name"] / ["arguments"]
# 前没有检查 key 是否存在。流式首个 tool_call chunk 可能不含这些 key。


def _patched_subtract(self, resp, prev_resp):
    import json

    resp_copy = json.loads(json.dumps(resp))
    message = resp_copy["output"]["choices"][0]["message"]
    prev_message = json.loads(json.dumps(prev_resp))["output"]["choices"][0]["message"]

    message["content"] = message["content"].replace(
        prev_message.get("content", "") or "", ""
    )

    if message.get("tool_calls") and prev_message.get("tool_calls"):
        for index, tool_call in enumerate(message["tool_calls"]):
            function = tool_call["function"]
            prev_function = prev_message["tool_calls"][index]["function"]

            if "name" in function and "name" in prev_function:
                function["name"] = function["name"].replace(prev_function["name"], "")
            if "arguments" in function and "arguments" in prev_function:
                function["arguments"] = function["arguments"].replace(
                    prev_function["arguments"], ""
                )

    return resp_copy


ChatTongyi.subtract_client_response = _patched_subtract
# ========== 修复结束 ==========


@dataclass
class Config:
    """全局配置，单例语义 —— 模块级 CONFIG 实例"""

    # API 密钥
    api_key: str = field(
        default_factory=lambda: os.getenv("DASHSCOPE_API_KEY", "")
    )

    # LLM
    model_name: str = "qwen3-max"
    fast_model_name: str = "qwen-turbo"  # 快速模式用更快的模型
    temperature: float = 0.7

    # MCP 连接（阿里百炼高德地图）
    mcp_transport: str = "http"
    mcp_url: str = "https://dashscope.aliyuncs.com/api/v1/mcps/amap-maps/mcp"

    # 记忆（LangGraph Checkpointer）
    # "memory" → MemorySaver（内存，进程重启丢失，适合开发）
    # "sqlite" → SqliteSaver（本地持久化，重启不丢失）
    checkpointer_type: str = "memory"

    # 工具领域映射
    tool_domains: dict = field(default_factory=lambda: {
        "poi":     ["maps_text_search", "maps_search_detail"],
        "weather": ["maps_weather"],
        "route":   [
            "maps_direction_walking_by_address",
            "maps_direction_driving_by_address",
            "maps_direction_transit_integrated_by_address",
        ],
    })

    # 自动检查初始化
    def __post_init__(self):
        if not self.api_key:
            raise ValueError("请配置 DASHSCOPE_API_KEY")

    # 创建模型实例对象
    def create_llm(self) -> ChatTongyi:
        return ChatTongyi(
            model=self.model_name,
            api_key=self.api_key,
            temperature=self.temperature,
            streaming=True,          # ← 启用水龙头，流式输出最远走到这里
        )

    def create_fast_llm(self) -> ChatTongyi:
        """快速模式专用 LLM——使用更快更便宜的模型"""
        return ChatTongyi(
            model=self.fast_model_name,
            api_key=self.api_key,
            temperature=self.temperature,
            streaming=True,
        )

    # 创建 Checkpointer（用于 Agent 记忆）
    def create_checkpointer(self):
        """创建 LangGraph checkpointer，类型由 checkpointer_type 控制。

        - "memory": MemorySaver，纯内存，进程重启丢失
        - "sqlite": SqliteSaver，本地 SQLite 持久化
        """
        if self.checkpointer_type == "sqlite":
            try:
                from langgraph.checkpoint.sqlite import SqliteSaver
                return SqliteSaver.from_conn_string("travel_agent_memory.db")
            except ImportError:
                import warnings
                warnings.warn(
                    "langgraph-checkpoint-sqlite 未安装，已回退为 MemorySaver。"
                    "安装命令: pip install langgraph-checkpoint-sqlite"
                )
        # 默认 → MemorySaver（零依赖）
        from langgraph.checkpoint.memory import MemorySaver
        return MemorySaver()


CONFIG = Config()
