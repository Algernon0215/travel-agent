"""
行程规划总控 Agent —— 持有子 Agent 作为工具，统一编排并流式输出最终行程。
"""
import asyncio
import re
import time
from typing import AsyncIterator
from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_core.language_models import BaseChatModel

from mcp_client import McpClientManager
from agents.specialist import SpecialistAgent
from prompts import (
    HOTEL_AGENT_PROMPT,
    ATTRACTION_AGENT_PROMPT,
    WEATHER_AGENT_PROMPT,
    PLANNER_AGENT_PROMPT,
)

# 工具名 → 用户友好的中文标签
TOOL_LABELS = {
    "query_weather":     ("🌤️", "查询天气"),
    "search_hotel":      ("🏨", "搜索酒店"),
    "search_attraction": ("🏛️", "搜索景点"),
    "maps_direction_walking_by_address":             ("🚶", "规划步行路线"),
    "maps_direction_driving_by_address":             ("🚗", "规划驾车路线"),
    "maps_direction_transit_integrated_by_address":  ("🚌", "规划公交路线"),
}

# MCP 内部工具名（子 Agent 调用时不向外暴露）
_SILENCED_TOOLS = {
    "maps_weather", "maps_text_search", "maps_search_detail",
    "maps_direction_walking", "maps_direction_driving",
    "maps_direction_transit_integrated", "maps_direction_bicycling",
    "maps_distance", "maps_geo", "maps_regeocode",
    "maps_ip_location", "maps_around_search",
}

# 匹配子 Agent 内部泄漏的 [TOOL_CALL:...] 模式
_TOOL_CALL_PATTERN = re.compile(r"\[TOOL_CALL:[^\]]*\]")


class TripPlanner:
    """
    旅行规划总控智能体。

    架构:
      Planner (总控)
        ├── search_hotel      → HotelAgent      → MCP: maps_text_search
        ├── search_attraction → AttractionAgent → MCP: maps_text_search
        ├── query_weather     → WeatherAgent    → MCP: maps_weather
        └── maps_direction_*  → 直接 MCP 路线工具

    用法:
        planner = TripPlanner(llm)
        await planner.build()

        # 非流式
        result = await planner.invoke("杭州3日游...")

        # 流式（逐 token 输出到控制台）
        async for token in planner.stream("杭州3日游..."):
            print(token, end="", flush=True)
    """

    def __init__(self, llm: BaseChatModel):
        self.llm = llm
        self.mcp = McpClientManager()

        # 子 Agent（build 时初始化）
        self._hotel_agent: SpecialistAgent | None = None
        self._attraction_agent: SpecialistAgent | None = None
        self._weather_agent: SpecialistAgent | None = None

        # 顶层 Planner Agent
        self._agent = None

        # checkpointer（build 时注入，支持记忆）
        self._checkpointer = None

        # 快速模式 LLM（懒加载，复用实例）
        self._fast_llm = None

    # ==================== 构建 ====================

    async def build(self, checkpointer=None):
        """初始化所有子 Agent + 组装 Planner。

        Args:
            checkpointer: LangGraph checkpointer（如 MemorySaver / SqliteSaver）。
                          传入后 Agent 拥有对话记忆能力，通过 thread_id 区分会话。
        """
        if self._agent is not None and checkpointer is self._checkpointer:
            return

        self._checkpointer = checkpointer

        # 后台预热：预加载热门城市的 MCP 数据
        asyncio.create_task(self._warmup_cache())

        # 1. 按领域加载 MCP 工具
        poi_tools = await self.mcp.get_tools_for("poi")
        weather_tools = await self.mcp.get_tools_for("weather")
        route_tools = await self.mcp.get_tools_for("route")

        # 2. 创建子 Agent
        self._hotel_agent = SpecialistAgent(
            self.llm, "HotelAgent", HOTEL_AGENT_PROMPT, poi_tools
        )
        self._attraction_agent = SpecialistAgent(
            self.llm, "AttractionAgent", ATTRACTION_AGENT_PROMPT, poi_tools
        )
        self._weather_agent = SpecialistAgent(
            self.llm, "WeatherAgent", WEATHER_AGENT_PROMPT, weather_tools
        )
        await self._hotel_agent.build()
        await self._attraction_agent.build()
        await self._weather_agent.build()

        # 3. 将子 Agent 包装为 Tool
        @tool
        async def search_hotel(query: str) -> str:
            """搜索酒店。输入城市+偏好，返回酒店列表。"""
            return await self._hotel_agent.invoke(query)

        @tool
        async def search_attraction(query: str) -> str:
            """搜索景点。输入城市+类型偏好，返回景点列表。"""
            return await self._attraction_agent.invoke(query)

        @tool
        async def query_weather(query: str) -> str:
            """查询天气。输入城市+日期，返回天气概况。"""
            return await self._weather_agent.invoke(query)

        # 4. 组装 Planner：子 Agent 工具 + 路线 MCP 工具 + RAG 知识库
        from rag.retriever import search_knowledge
        all_tools = [search_hotel, search_attraction, query_weather,
                     search_knowledge, *route_tools]

        create_kwargs = dict(
            model=self.llm,
            tools=all_tools,
            system_prompt=PLANNER_AGENT_PROMPT,
        )
        if checkpointer is not None:
            create_kwargs["checkpointer"] = checkpointer

        self._agent = create_agent(**create_kwargs)

    # ==================== 非流式调用 ====================

    async def invoke(self, user_input: str, thread_id: str = "default") -> str:
        """输入自然语言需求，返回完整旅行计划。

        Args:
            user_input: 用户自然语言需求
            thread_id: 会话 ID（用于记忆隔离，同 ID 共享对话历史）
        """
        await self.build()
        config = {"configurable": {"thread_id": thread_id}}
        result = await self._agent.ainvoke(
            {"messages": [{"role": "user", "content": user_input}]},
            config=config,
        )
        return result["messages"][-1].content

    # ==================== 流式调用 ====================

    async def stream(self, user_input: str, thread_id: str = "default") -> AsyncIterator[str]:
        """
        流式输出旅行计划。

        逐 token yield 文本 + 工具调用状态标记:
          - 普通 token: 直接 yield（过滤掉子 Agent 内部 TOOL_CALL 泄漏）
          - 工具开始:   yield "\\n[调用: tool_name]\\n"
          - 工具结束:   yield "\\n[完成: tool_name]\\n"

        Args:
            user_input: 用户自然语言需求
            thread_id: 会话 ID（用于记忆隔离，同 ID 共享对话历史）
        """
        await self.build()

        config = {"configurable": {"thread_id": thread_id}}
        async for event in self._agent.astream_events(
            {"messages": [{"role": "user", "content": user_input}]},
            config=config,
            version="v2",
        ):
            kind = event.get("event", "")

            if kind == "on_chat_model_stream":
                content = event["data"]["chunk"].content
                if content:
                    # 过滤子 Agent 内部 TOOL_CALL 格式泄漏
                    content = _TOOL_CALL_PATTERN.sub("", content)
                    if content.strip():
                        yield content

            elif kind == "on_tool_start":
                name = event.get("name", "unknown")
                # 过滤内部 MCP 工具（仅展示用户可见的封装工具和路线工具）
                if name in _SILENCED_TOOLS:
                    continue
                emoji, label = TOOL_LABELS.get(name, ("🔧", name))
                yield f"\n{emoji} {label}...\n"

            elif kind == "on_tool_end":
                name = event.get("name", "unknown")
                if name in _SILENCED_TOOLS:
                    continue
                if name in TOOL_LABELS:
                    pass  # 静默处理，避免刷屏

    # ==================== 快速模式 ====================

    # MCP 结果内存缓存（城市 → 数据，避免重复请求）
    _mcp_cache: dict = {}
    _mcp_cache_ttl = 600  # 缓存 10 分钟
    _warmup_cities = ["北京", "上海", "杭州", "成都", "深圳", "长沙"]  # 热门城市预热

    async def _warmup_cache(self):
        """后台预加载热门城市的 MCP 数据，首次规划时直接命中缓存。"""
        try:
            weather_tools = await self.mcp.get_tools_for("weather")
            poi_tools = await self.mcp.get_tools_for("poi")
            mw = next((t for t in weather_tools if t.name == "maps_weather"), None)
            ms = next((t for t in poi_tools if t.name == "maps_text_search"), None)
            if not mw or not ms:
                return

            for city in self._warmup_cities:
                if f"fast_{city}" in self._mcp_cache:
                    continue
                try:
                    w, h, a = await asyncio.gather(
                        asyncio.wait_for(self._safe_fetch(mw, {"city": city}, "天气"), timeout=8),
                        asyncio.wait_for(self._safe_fetch(ms, {"keywords": "酒店", "city": city}, "酒店"), timeout=8),
                        asyncio.wait_for(self._safe_fetch(ms, {"keywords": "景点 旅游", "city": city}, "景点"), timeout=8),
                    )
                    self._mcp_cache[f"fast_{city}"] = {
                        "ts": time.time(), "data": (w, h, a)
                    }
                except Exception:
                    pass  # 单个城市失败不影响整体
        except Exception:
            pass  # 预热整体失败不影响主流程

    async def plan_fast(self, user_input: str, thread_id: str = "fast") -> str:
        """快速规划（非流式），返回完整文本。"""
        self._fast_llm = getattr(self, '_fast_llm', None)
        context, _ = await self._fetch_context(user_input)
        return await self._synthesize(context, user_input, stream=False)

    async def plan_fast_stream(self, user_input: str, thread_id: str = "fast") -> AsyncIterator[str]:
        """快速规划（流式）：展示思考过程 + 逐 token yield。

        流程:
          1. 逐步骤展示数据加载状态（天气→酒店→景点）
          2. 流式输出 LLM 生成的旅行计划
        """
        import asyncio
        import time

        city = self._extract_city(user_input)
        cache_key = f"fast_{city}"
        now = time.time()
        cached = self._mcp_cache.get(cache_key)

        # ── 第一步：获取数据（串行展示思考过程） ──
        if cached and (now - cached["ts"]) < self._mcp_cache_ttl:
            weather_info, hotel_info, attraction_info = cached["data"]
            yield "📡 数据来自缓存，无需重新查询\n\n"
        else:
            weather_tools = await self.mcp.get_tools_for("weather")
            poi_tools = await self.mcp.get_tools_for("poi")
            maps_weather = next((t for t in weather_tools if t.name == "maps_weather"), None)
            maps_search = next((t for t in poi_tools if t.name == "maps_text_search"), None)

            yield "🔍 正在查询实时天气...\n\n"
            weather_info = await self._safe_fetch(maps_weather, {"city": city}, "天气")

            yield "🔍 正在搜索酒店信息...\n\n"
            hotel_info = await self._safe_fetch(maps_search, {"keywords": "酒店", "city": city}, "酒店")

            yield "🔍 正在搜索景点信息...\n\n"
            attraction_info = await self._safe_fetch(maps_search, {"keywords": "景点 旅游", "city": city}, "景点")

            self._mcp_cache[cache_key] = {
                "ts": now, "data": (weather_info, hotel_info, attraction_info)
            }

        yield "📡 数据已获取，AI 正在生成旅行计划...\n\n"

        # ── 第二步：组装上下文 ──
        def _truncate(text: str, max_chars: int = 800) -> str:
            return text if len(text) <= max_chars else text[:max_chars] + "...(截断)"

        # RAG 知识注入
        knowledge_text = ""
        try:
            from rag.vector_store import get_knowledge_store
            store = get_knowledge_store()
            docs = store.search(user_input, k=2, city=city)
            if docs:
                knowledge_text = "\n".join(
                    f"【{d.metadata.get('topic', '知识')}】{d.page_content[:300]}"
                    for d in docs
                )
        except Exception:
            pass

        context = (
            f"天气:{_truncate(weather_info, 500)}\n"
            f"酒店:{_truncate(hotel_info, 800)}\n"
            f"景点:{_truncate(attraction_info, 800)}\n"
            + (f"知识库:{knowledge_text}\n" if knowledge_text else "") +
            f"用户需求:{user_input}"
        )

        # ── 第三步：流式 LLM 合成 ──
        async for token in self._synthesize_stream(context, user_input):
            yield token

    async def _safe_fetch(self, tool, kwargs: dict, label: str) -> str:
        """安全调用 MCP 工具，带指数退避重试 + 超时 + 日志。"""
        import asyncio
        from monitor import log_mcp_call

        if not tool:
            return f"{label}工具未加载"
        t0 = time.time()
        last_err = ""
        for attempt in range(3):
            try:
                result = await asyncio.wait_for(tool.ainvoke(kwargs), timeout=10)
                log_mcp_call(label, (time.time()-t0)*1000, True)
                return str(result)
            except asyncio.TimeoutError:
                last_err = "超时"
            except Exception as e:
                last_err = str(e)[:80]
            if attempt < 2:
                wait = 2 ** attempt  # 1s, 2s
                await asyncio.sleep(wait)
        log_mcp_call(label, (time.time()-t0)*1000, False, last_err)
        return f"{label}数据暂时不可用（{last_err}）"

    # ==================== 快速模式内部方法 ====================

    async def _fetch_context(self, user_input: str) -> tuple[str, bool]:
        """并行获取 MCP 数据，返回 (context, cache_hit)。"""
        import asyncio
        import time

        city = self._extract_city(user_input)
        cache_key = f"fast_{city}"
        now = time.time()
        cached = self._mcp_cache.get(cache_key)

        if cached and (now - cached["ts"]) < self._mcp_cache_ttl:
            weather_info, hotel_info, attraction_info = cached["data"]
            cache_hit = True
        else:
            weather_tools = await self.mcp.get_tools_for("weather")
            poi_tools = await self.mcp.get_tools_for("poi")
            maps_weather = next((t for t in weather_tools if t.name == "maps_weather"), None)
            maps_search = next((t for t in poi_tools if t.name == "maps_text_search"), None)

            async def _fetch(name, **kwargs):
                tool = maps_weather if name == "weather" else maps_search
                if not tool:
                    return f"{name}工具未加载"
                try:
                    return str(await tool.ainvoke(kwargs))
                except Exception:
                    return f"{name}暂时不可用"

            weather_info, hotel_info, attraction_info = await asyncio.gather(
                _fetch("weather", city=city),
                _fetch("hotel", keywords="酒店", city=city),
                _fetch("attraction", keywords="景点 旅游", city=city),
            )
            self._mcp_cache[cache_key] = {
                "ts": now, "data": (weather_info, hotel_info, attraction_info)
            }
            cache_hit = False

        def _truncate(text: str, max_chars: int = 800) -> str:
            return text if len(text) <= max_chars else text[:max_chars] + "...(截断)"

        # RAG 知识库检索：将相关知识注入上下文
        knowledge_text = ""
        try:
            from rag.vector_store import get_knowledge_store
            rag_store = get_knowledge_store()
            rag_docs = rag_store.search(user_input, k=3, city=city)
            if rag_docs:
                knowledge_text = "\n".join(
                    f"【{d.metadata.get('topic', '知识')}】{d.page_content[:400]}"
                    for d in rag_docs
                )
        except Exception:
            pass

        # 历史计划检索：用户提及"上次""和之前一样"时，匹配历史计划
        history_text = ""
        history_keywords = ["上次", "之前", "上回", "历史", "一样", "差不多", "类似", "同样", "继续"]
        if any(kw in user_input for kw in history_keywords):
            try:
                from rag.plan_history import get_history_store
                history_text = get_history_store().build_context(user_input, k=2)
            except Exception:
                pass

        context = (
            f"天气:{_truncate(weather_info, 500)}\n"
            f"酒店:{_truncate(hotel_info, 800)}\n"
            f"景点:{_truncate(attraction_info, 800)}\n"
            + (f"知识库:{knowledge_text}\n" if knowledge_text else "")
            + (history_text if history_text else "") +
            f"用户需求:{user_input}"
        )
        return context, cache_hit

    async def _synthesize(self, context: str, user_input: str, stream: bool) -> str:
        """单次 LLM 调用合成计划（非流式）。"""
        from config import CONFIG
        from prompts import PLANNER_FAST_PROMPT
        from langchain_core.messages import SystemMessage, HumanMessage

        if self._fast_llm is None:
            self._fast_llm = CONFIG.create_fast_llm()
        messages = [
            SystemMessage(content=PLANNER_FAST_PROMPT),
            HumanMessage(content=context),
        ]
        result = await self._fast_llm.ainvoke(messages)
        return result.content

    async def _synthesize_stream(self, context: str, user_input: str) -> AsyncIterator[str]:
        """单次 LLM 调用合成计划（流式），带日志。"""
        from config import CONFIG
        from prompts import PLANNER_FAST_PROMPT
        from langchain_core.messages import SystemMessage, HumanMessage
        from monitor import log_llm_call

        if self._fast_llm is None:
            self._fast_llm = CONFIG.create_fast_llm()
        messages = [
            SystemMessage(content=PLANNER_FAST_PROMPT),
            HumanMessage(content=context),
        ]
        t0 = time.time()
        try:
            async for chunk in self._fast_llm.astream(messages):
                content = chunk.content
                if isinstance(content, str) and content:
                    yield content
            log_llm_call(CONFIG.fast_model_name, (time.time()-t0)*1000, 0, 0, True)
        except Exception as e:
            log_llm_call(CONFIG.fast_model_name, (time.time()-t0)*1000, 0, 0, False)
            raise

    def validate_completeness(self, plan: dict) -> tuple[bool, list[str]]:
        """验证计划字段完整率。

        Returns:
            (是否通过, 缺失字段列表)
        """
        issues = []
        days = plan.get("days", [])
        for i, day in enumerate(days):
            d = day.get("date", "")
            # 交通方式
            if not day.get("transportation"):
                issues.append(f"Day{i+1}: 缺少交通方式")
            # 酒店（最后一天可无酒店）
            hotel = day.get("hotel") or {}
            if i < len(days) - 1 and not hotel.get("name"):
                issues.append(f"Day{i+1}: 缺少酒店（非最后一天）")
            # 景点
            attrs = day.get("attractions", [])
            if not attrs or not any(a.get("name") for a in attrs):
                issues.append(f"Day{i+1}: 缺少景点（至少需要1个）")
            # 餐饮
            meals = day.get("meals", [])
            meal_types = {m.get("type") for m in meals}
            for required in ["breakfast", "lunch", "dinner"]:
                if required not in meal_types:
                    issues.append(f"Day{i+1}: 缺少{required}")
        return len(issues) == 0, issues

    def validate_plan_data(self, plan: dict, city: str) -> tuple[bool, list[str]]:
        """验证计划中的酒店/景点名称是否来自 MCP 真实数据。

        Args:
            plan: 解析后的旅行计划 JSON
            city: 用户输入的城市名

        Returns:
            (是否通过, 问题列表)
        """
        issues = []
        cache_key = f"fast_{city}"
        cached = self._mcp_cache.get(cache_key)
        if not cached:
            return True, []  # 无缓存数据，跳过验证

        weather_info, hotel_info, attraction_info = cached["data"]

        # 简化：直接用子串匹配代替复杂的关键词提取
        # MCP 数据是全文本，直接在全文里搜酒店/景点名是否存在
        def _in_mcp_data(name: str, data_text: str) -> bool:
            """检查 name 是否在 MCP 原始数据中出现（子串或相似匹配）。"""
            if not name or not data_text:
                return True  # 无数据可验证，跳过
            # 精确子串
            if name in data_text:
                return True
            # 取前 4 个中文字符做模糊匹配
            cn = "".join(re.findall(r"[一-鿿]", name))[:4]
            if len(cn) >= 3 and cn in data_text:
                return True
            # 反过来：MCP 数据中是否有片段的子串包含在 name 中
            import re as _re2
            for match in _re2.finditer(r"[一-鿿]{3,15}", data_text):
                if match.group() in name:
                    return True
            return False

        for day in plan.get("days", []):
            hotel = day.get("hotel") or {}
            hotel_name = hotel.get("name", "")
            if hotel_name and not _in_mcp_data(hotel_name, hotel_info):
                issues.append(f"酒店「{hotel_name}」可能非 MCP 真实数据")

            for attr in day.get("attractions", []):
                attr_name = attr.get("name", "")
                if attr_name and not _in_mcp_data(attr_name, attraction_info):
                    issues.append(f"景点「{attr_name}」可能非 MCP 真实数据")

        return len(issues) == 0, issues

    @staticmethod
    def _partial_match(name: str, mcp_name: str) -> bool:
        """模糊匹配：检查 name 是否包含 mcp_name 的核心部分，或反之。"""
        if name in mcp_name or mcp_name in name:
            return True
        # 取前 4 个汉字比较
        import re
        cn_chars = lambda s: "".join(re.findall(r"[一-鿿]", s))
        n = cn_chars(name)[:4]
        m = cn_chars(mcp_name)[:4]
        return len(n) >= 3 and len(m) >= 3 and (n in m or m in n)

    async def plan_compare(self, user_input: str) -> str:
        """多目的地对比：并行生成两个城市计划，输出对比表格。

        检测 "XX vs XX" "XX和XX对比" "XX还是XX好" 等模式。
        """
        import asyncio as _aio
        import re as _re

        # 提取两个城市
        cities = _re.findall(r"([一-龥]{2,3})(?:和|与|跟|VS|vs|对比|比较|哪个|还是)", user_input)
        if len(cities) < 2:
            # 尝试匹配 "A还是B" 模式
            m = _re.search(r"([一-龥]{2,3}).*?(?:还是|或者).*?([一-龥]{2,3})", user_input)
            if m:
                cities = [m.group(1), m.group(2)]

        if len(cities) < 2:
            return "未能识别两个城市，请使用格式：「杭州和成都对比」"

        c1, c2 = cities[0], cities[1]

        # 并行生成两份计划
        plan_a, plan_b = await _aio.gather(
            self.plan_fast(f"{c1}1日游，中等预算"),
            self.plan_fast(f"{c2}1日游，中等预算"),
        )

        from render import parse_plan
        p1 = parse_plan(plan_a)
        p2 = parse_plan(plan_b)

        # 组装对比
        def _extract(plan_dict, key, default="?"):
            if not plan_dict: return default
            b = plan_dict.get("budget", {}) or {}
            days = plan_dict.get("days", [])
            attrs = [a.get("name","") for d in days for a in d.get("attractions",[]) if a.get("name")]
            w = plan_dict.get("weather_info", [{}])[0] if plan_dict.get("weather_info") else {}
            if key == "city": return plan_dict.get("city", c1)
            if key == "budget": return str(b.get("total", "?")) + "元"
            if key == "attractions": return "、".join(attrs[:5]) or "未找到"
            if key == "weather": return f"{w.get('day_temp','?')}°C {w.get('day_weather','?')}"
            if key == "hotel": return str(days[0].get("hotel",{}).get("estimated_cost","?"))+"元/晚" if days else "?"
            return "?"

        return f"""## {c1} vs {c2} 旅行对比

| 维度 | {c1} | {c2} |
|------|------|------|
| 预算 | {_extract(p1,'budget')} | {_extract(p2,'budget')} |
| 天气 | {_extract(p1,'weather')} | {_extract(p2,'weather')} |
| 酒店 | {_extract(p1,'hotel')} | {_extract(p2,'hotel')} |
| 景点 | {_extract(p1,'attractions')} | {_extract(p2,'attractions')} |

**建议**：如预算优先选{c1 if int(_extract(p1,'budget','0').replace('元','')) < int(_extract(p2,'budget','0').replace('元','')) else c2}，如景点丰富度优先选{"" if len(_extract(p1,'attractions')) > len(_extract(p2,'attractions')) else ""}。"""

    @staticmethod
    def _extract_city(user_input: str) -> str:
        """从用户输入中提取城市名"""
        import re
        # 匹配 "XX市" / "XX日游" / "XX3日" / "XX旅游" 等模式
        m = re.search(r"([一-龥]{2,3})(?:市|日游|日|游|\d|旅游|旅行|有什么|的)", user_input)
        if m:
            return m.group(1)
        # fallback: 取开头的连续中文（2-3字）
        m = re.search(r"^[一-龥]{2,3}", user_input)
        if m:
            return m.group(0)
        return user_input[:3]
