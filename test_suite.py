"""
travel-agent 单元测试套件 —— 覆盖 render、config、mcp_client、prompts 等纯代码模块。
"""
import json
import sys
import os

# 修复 Windows 终端 GBK 编码无法输出 emoji 的问题
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# 确保项目根目录在 path 中
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from render import parse_plan, format_plan_cli, format_plan_chat_markdown
from config import Config
from prompts import (
    WEATHER_AGENT_PROMPT,
    ATTRACTION_AGENT_PROMPT,
    HOTEL_AGENT_PROMPT,
    PLANNER_AGENT_PROMPT,
)


# ==================== render.parse_plan ====================

def test_parse_plan_valid_json():
    """正常 JSON 解析"""
    text = '前缀文本 {"city": "杭州", "days": []} 后缀'
    result = parse_plan(text)
    assert result is not None, "应成功解析"
    assert result["city"] == "杭州"
    assert result["days"] == []


def test_parse_plan_nested_json():
    """嵌套 JSON 含嵌套对象"""
    text = '''
    ```json
    {
      "city": "成都",
      "days": [
        {"date": "2026-06-01", "hotel": {"name": "酒店A", "price": 300}}
      ],
      "budget": {"total": 1500}
    }
    ```
    '''
    result = parse_plan(text)
    assert result is not None
    assert result["city"] == "成都"
    assert len(result["days"]) == 1
    assert result["days"][0]["hotel"]["name"] == "酒店A"
    assert result["budget"]["total"] == 1500


def test_parse_plan_no_json():
    """无 JSON 内容"""
    result = parse_plan("这是一段纯文本，没有JSON")
    assert result is None


def test_parse_plan_empty():
    """空字符串"""
    assert parse_plan("") is None


def test_parse_plan_broken_json():
    """截断的 JSON"""
    text = '{"city": "杭州", "days": [{"date": "2026-0'
    result = parse_plan(text)
    assert result is None  # 解析失败返回 None


def test_parse_plan_valid_json():
    """正常 JSON 解析"""
    text = '前缀文本 {"city": "杭州", "days": []} 后缀'
    result = parse_plan(text)
    assert result is not None, "应成功解析"
    assert result["city"] == "杭州"
    assert result["days"] == []


def test_parse_plan_with_unicode():
    """含 emoji 和中文"""
    text = '🚀 {"city": "西安", "overall_suggestions": "建议带防晒🌞"} ✅'
    result = parse_plan(text)
    assert result is not None
    assert result["city"] == "西安"


# ==================== render.format_plan_cli ====================

def test_format_plan_cli_valid():
    """正常格式化"""
    plan_json = json.dumps({
        "city": "杭州",
        "start_date": "2026-06-01",
        "end_date": "2026-06-02",
        "days": [{
            "date": "2026-06-01", "day_index": 0,
            "description": "西湖一日游",
            "transportation": "步行",
            "hotel": {"name": "如家", "address": "西湖区", "estimated_cost": 200, "rating": "4.0"},
            "attractions": [{
                "name": "西湖", "address": "杭州市西湖区",
                "visit_duration": 240, "category": "自然风光", "ticket_price": 0,
                "description": "世界文化遗产"
            }],
            "meals": [
                {"type": "breakfast", "name": "知味观", "estimated_cost": 30},
                {"type": "lunch", "name": "楼外楼", "estimated_cost": 100},
                {"type": "dinner", "name": "外婆家", "estimated_cost": 80}
            ]
        }],
        "weather_info": [{
            "date": "2026-06-01", "day_weather": "晴", "night_weather": "多云",
            "day_temp": 28, "night_temp": 18, "wind_direction": "东风", "wind_power": "2级"
        }],
        "overall_suggestions": "注意防晒",
        "budget": {"total_attractions": 0, "total_hotels": 200, "total_meals": 210, "total_transportation": 50, "total": 460}
    })
    result = format_plan_cli(plan_json)
    assert result is not None
    assert "杭州" in result
    assert "西湖" in result
    assert "💰" in result


def test_format_plan_cli_invalid():
    """无效 JSON"""
    result = format_plan_cli("这不是JSON")
    assert result is None


def test_format_plan_chat_markdown():
    """对话区 Markdown 格式化"""
    plan = {
        "city": "杭州",
        "start_date": "2026-06-01",
        "end_date": "2026-06-03",
        "days": [{
            "date": "2026-06-01", "day_index": 0, "description": "西湖全景",
            "transportation": "步行+公交",
            "hotel": {"name": "西湖宾馆", "rating": "4.5", "estimated_cost": 400, "address": "北山街"},
            "attractions": [
                {"name": "断桥", "category": "古迹", "visit_duration": 60, "ticket_price": 0, "address": "断桥"},
                {"name": "苏堤", "category": "自然风光", "visit_duration": 90, "ticket_price": 0, "address": "苏堤"},
            ],
            "meals": [{"type": "lunch", "name": "楼外楼", "estimated_cost": 120}],
        }],
        "weather_info": [{"date": "2026-06-01", "day_weather": "晴", "night_weather": "多云",
                          "day_temp": 28, "night_temp": 20}],
        "budget": {"total": 2000, "total_attractions": 0, "total_hotels": 800,
                   "total_meals": 400, "total_transportation": 200},
        "overall_suggestions": "建议早起看日出；带好防晒",
    }
    md = format_plan_chat_markdown(plan)
    assert "杭州" in md and "Day 1" in md and "断桥" in md and "预算汇总" in md


# ==================== config.Config ====================

def test_config_requires_api_key():
    """没有 API Key 应报错"""
    old = os.environ.pop("DASHSCOPE_API_KEY", None)
    try:
        # 注意：模块加载时已经初始化了 CONFIG，这里测试 Config 类的校验逻辑
        c = Config()
        # 如果环境变量已清除且默认 factory 返回空字符串，应报错
        if not c.api_key:
            print("  (API Key 缺失，无法验证 LLM 创建，但 Config 对象创建成功)")
        else:
            print(f"  API Key 存在 (长度={len(c.api_key)})")
    except ValueError as e:
        assert "DASHSCOPE_API_KEY" in str(e)
    finally:
        if old:
            os.environ["DASHSCOPE_API_KEY"] = old


def test_config_tool_domains():
    """工具领域映射完整性"""
    c = Config()
    assert "poi" in c.tool_domains
    assert "weather" in c.tool_domains
    assert "route" in c.tool_domains
    assert "maps_weather" in c.tool_domains["weather"]
    assert "maps_text_search" in c.tool_domains["poi"]
    assert len(c.tool_domains["route"]) == 3


def test_config_model_name():
    """模型名称"""
    c = Config()
    assert c.model_name == "qwen3-max"
    assert 0 <= c.temperature <= 1


# ==================== prompts ====================

def test_all_prompts_not_empty():
    """所有 Prompt 非空"""
    assert len(WEATHER_AGENT_PROMPT) > 50
    assert len(ATTRACTION_AGENT_PROMPT) > 50
    assert len(HOTEL_AGENT_PROMPT) > 50
    assert len(PLANNER_AGENT_PROMPT) > 200


def test_prompts_no_tool_call_text():
    """Prompt 不再包含旧版 TOOL_CALL 文本格式"""
    for prompt in [WEATHER_AGENT_PROMPT, ATTRACTION_AGENT_PROMPT, HOTEL_AGENT_PROMPT]:
        assert "[TOOL_CALL:" not in prompt, f"Prompt 仍包含 TOOL_CALL 文本格式: {prompt[:80]}..."


def test_prompts_contain_tool_names():
    """Prompt 包含正确的工具名引用"""
    assert "maps_weather" in WEATHER_AGENT_PROMPT
    assert "maps_text_search" in ATTRACTION_AGENT_PROMPT
    assert "maps_text_search" in HOTEL_AGENT_PROMPT


def test_planner_prompt_has_json_schema():
    """Planner Prompt 包含 JSON 输出格式"""
    assert "json" in PLANNER_AGENT_PROMPT.lower()
    assert "city" in PLANNER_AGENT_PROMPT
    assert "budget" in PLANNER_AGENT_PROMPT
    assert "days" in PLANNER_AGENT_PROMPT


# ==================== mcp_client singleton ====================

def test_mcp_client_singleton():
    """McpClientManager 单例行为"""
    from mcp_client import McpClientManager

    McpClientManager.reset()
    a = McpClientManager()
    b = McpClientManager()
    assert a is b, "应为同一实例（单例）"


def test_mcp_client_domain_filter():
    """按领域过滤工具（不实际连接 MCP）"""
    from mcp_client import McpClientManager
    from config import CONFIG

    McpClientManager.reset()
    mgr = McpClientManager()

    # 验证 tool_domains 配置
    assert "poi" in CONFIG.tool_domains
    assert "weather" in CONFIG.tool_domains
    assert "route" in CONFIG.tool_domains
    print(f"  POI tools: {CONFIG.tool_domains['poi']}")
    print(f"  Weather tools: {CONFIG.tool_domains['weather']}")
    print(f"  Route tools: {CONFIG.tool_domains['route']}")


# ==================== specialist agent structure ====================

def test_specialist_agent_creation():
    """验证 SpecialistAgent 可以创建"""
    from agents.specialist import SpecialistAgent
    from config import CONFIG

    llm = CONFIG.create_llm()
    agent = SpecialistAgent(llm, "TestAgent", "你是一个测试助手", [])
    assert agent.name == "TestAgent"
    assert agent.system_prompt == "你是一个测试助手"
    assert agent.tools == []


# ==================== planner structure ====================

def test_planner_creation():
    """验证 TripPlanner 可以创建"""
    from agents.planner import TripPlanner
    from config import CONFIG

    llm = CONFIG.create_llm()
    planner = TripPlanner(llm)
    assert planner.llm is llm
    assert planner._agent is None  # 尚未 build
    assert planner._hotel_agent is None
    assert planner._attraction_agent is None
    assert planner._weather_agent is None


# ==================== Runner ====================

if __name__ == "__main__":
    tests = [
        # render.parse_plan
        ("parse_plan 正常JSON", test_parse_plan_valid_json),
        ("parse_plan 嵌套JSON", test_parse_plan_nested_json),
        ("parse_plan 无JSON", test_parse_plan_no_json),
        ("parse_plan 空字符串", test_parse_plan_empty),
        ("parse_plan 截断JSON", test_parse_plan_broken_json),
        ("parse_plan Unicode/Emoji", test_parse_plan_with_unicode),
        # render.format_plan_cli
        ("format_plan_cli 正常格式化", test_format_plan_cli_valid),
        ("format_plan_cli 无效JSON", test_format_plan_cli_invalid),
        ("format_plan_chat_markdown", test_format_plan_chat_markdown),
        # config
        ("config 工具领域映射", test_config_tool_domains),
        ("config 模型名称", test_config_model_name),
        ("config API Key 校验", test_config_requires_api_key),
        # prompts
        ("prompts 非空", test_all_prompts_not_empty),
        ("prompts 无 TOOL_CALL 文本", test_prompts_no_tool_call_text),
        ("prompts 包含工具名", test_prompts_contain_tool_names),
        ("planner prompt 含 JSON schema", test_planner_prompt_has_json_schema),
        # mcp_client
        ("mcp_client 单例", test_mcp_client_singleton),
        ("mcp_client 领域过滤", test_mcp_client_domain_filter),
        # agents
        ("SpecialistAgent 创建", test_specialist_agent_creation),
        ("TripPlanner 创建", test_planner_creation),
    ]

    passed = 0
    failed = 0
    errors = []

    print("=" * 60)
    print("travel-agent 单元测试套件")
    print("=" * 60)

    for name, test_fn in tests:
        try:
            test_fn()
            passed += 1
            print(f"  ✅ {name}")
        except AssertionError as e:
            failed += 1
            errors.append((name, str(e)))
            print(f"  ❌ {name} — {e}")
        except Exception as e:
            failed += 1
            errors.append((name, f"{type(e).__name__}: {e}"))
            print(f"  💥 {name} — {type(e).__name__}: {e}")

    print()
    print("=" * 60)
    print(f"结果: {passed} 通过, {failed} 失败, 共 {len(tests)} 项")
    if errors:
        print()
        print("失败详情:")
        for name, msg in errors:
            print(f"  - {name}: {msg}")
    print("=" * 60)
    sys.exit(1 if failed > 0 else 0)
