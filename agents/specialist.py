"""
专业子 Agent —— POI 搜索 / 天气查询 / 酒店推荐。
每个实例封装一个独立的 LangGraph Agent，只持有自己领域的 MCP 工具。
"""
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool


class SpecialistAgent:
    """
    领域专家智能体。

    用法:
        agent = SpecialistAgent(llm, "POI搜索专家", system_prompt, tools)
        await agent.build()
        result = await agent.invoke("搜索北京故宫")
    """

    def __init__(
        self,
        llm: BaseChatModel,
        name: str,
        system_prompt: str,
        tools: list[BaseTool],
    ):
        self.llm = llm
        self.name = name
        self.system_prompt = system_prompt
        self.tools = tools
        self._agent = None

    async def build(self, checkpointer=None):
        """构建底层 LangGraph Agent。

        Args:
            checkpointer: LangGraph checkpointer，传入后 Agent 拥有对话记忆能力。
        """
        if self._agent is not None:
            return
        kwargs = dict(model=self.llm, tools=self.tools, system_prompt=self.system_prompt)
        if checkpointer is not None:
            kwargs["checkpointer"] = checkpointer
        self._agent = create_agent(**kwargs)

    async def invoke(self, user_input: str, thread_id: str = "") -> str:
        """非流式调用，带错误兜底。

        Args:
            user_input: 用户输入
            thread_id: 会话 ID（用于记忆隔离）
        """
        await self.build()
        config = {"configurable": {"thread_id": thread_id}} if thread_id else None
        try:
            result = await self._agent.ainvoke(
                {"messages": [{"role": "user", "content": user_input}]},
                **(dict(config=config) if config else {}),
            )
            return result["messages"][-1].content
        except Exception as e:
            # MCP 工具调用失败时返回可读的错误信息，而非直接崩溃
            return f"[{self.name} 执行失败: {e}]"

    async def stream(self, user_input: str, thread_id: str = ""):
        """
        流式调用，逐 token yield。

        用于内部被 Planner 调用时不需要流式，但保留能力。
        """
        await self.build()
        config = {"configurable": {"thread_id": thread_id}} if thread_id else None
        async for event in self._agent.astream_events(
            {"messages": [{"role": "user", "content": user_input}]},
            **(dict(config=config) if config else {}),
            version="v2",
        ):
            if event.get("event") == "on_chat_model_stream":
                content = event["data"]["chunk"].content
                if content:
                    yield content
