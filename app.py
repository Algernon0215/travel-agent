"""智能旅行助手 — Streamlit Web 界面。"""
import asyncio
import time
import uuid
import os
from datetime import date, timedelta

import streamlit as st
import streamlit.components.v1 as components

# ═══ 生产环境校验 ═══
from prod import validate_env, get_failover, get_request_queue, ERROR_MESSAGES
_env_result = validate_env()
if not _env_result["ok"]:
    print("❌ 环境变量缺失:", "; ".join(_env_result["errors"]))
    # 不阻止启动（warnings 允许运行但功能降级）
if _env_result["warnings"]:
    print("⚠️ 建议配置:", "; ".join(_env_result["warnings"]))
# 多 Key 容灾就绪
_failover_status = f"LLM keys: {get_failover().available_count} available"
print(f"✅ {_failover_status}")

# ═══════════════════════ 页面配置 ═══════════════════════
st.set_page_config(page_title="智能旅行助手", page_icon="🧳", layout="wide",
                   initial_sidebar_state="expanded")

# ═══════════════════════ 常量 ═══════════════════════
SB_W = 340       # 侧边栏宽度
CONTENT_W = 760  # 对话内容最大宽度
TOP_H = 52       # 顶栏高度
INPUT_H = 110    # 底栏预估高度（JS 会实测覆盖）

_CACHE_VERSION = "v14b-scroll-main"

SUGGESTIONS = [
    ("杭州 3 日游 · 西湖", "帮我生成一份3天的杭州旅游规划，喜欢自然风光和历史文化，中等预算，住西湖附近"),
    ("成都 2 日游 · 美食", "帮我生成一份2天的成都旅游规划，喜欢美食探店，中等预算，住春熙路附近"),
    ("北京 1 日游 · 经典", "帮我生成一份1天的北京旅游规划，故宫和长城，历史文化，中等预算"),
    ("三亚 5 日游 · 度假", "帮我生成一份5天的三亚旅游规划，休闲度假，住海景酒店，中等预算"),
    ("西安 3 日游 · 历史", "帮我生成一份3天的西安旅游规划，历史文化，中等预算"),
    ("云南 7 日游 · 自然", "帮我生成一份7天的云南旅游规划，自然风光，中等预算"),
]

# ═══════════════════════ CSS ═══════════════════════
st.markdown(f"""<style>
:root{{
    --sb:{SB_W}px;--cw:{CONTENT_W}px;--top:{TOP_H}px;--inp:{INPUT_H}px;
    --bg:#f8f8f8;--surface:#fff;--text:#1a1a1a;--sub:#7d7d7d;
    --border:#e8e8e8;--accent:#1a56db;--accent-light:#e8f0fe;
}}
html,body,.stApp{{
    background:var(--bg)!important;height:100vh!important;
    max-height:100vh!important;overflow:hidden!important
}}
[data-testid="stAppViewContainer"]{{
    height:100vh!important;max-height:100vh!important;overflow:hidden!important
}}
header[data-testid="stHeader"]{{display:none!important}}
[data-testid="stToolbar"]{{display:none!important}}
[data-testid="stDecoration"]{{display:none!important}}
footer{{display:none!important}}
[data-testid="stFooter"]{{display:none!important}}
/* 隐藏 components.html 空 iframe（底部椭圆框） */
iframe[title="streamlit_components_v1.components.html"],
[data-testid="stCustomComponentV1"] iframe,
[data-testid="stElementContainer"]:has(iframe[height="0"]) {{
    display:none!important;height:0!important;width:0!important;
    border:none!important;margin:0!important;padding:0!important;
    visibility:hidden!important;pointer-events:none!important
}}
section[data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"]{{
    border:none!important;box-shadow:none!important;border-radius:0!important
}}

/* ── 侧边栏 ── */
section[data-testid="stSidebar"]{{
    position:fixed!important;top:0!important;left:0!important;
    width:var(--sb)!important;height:100vh!important;
    background:#f2f2f2!important;border-right:1px solid var(--border)!important;
    z-index:300!important;overflow:visible!important;
}}
section[data-testid="stSidebar"] [data-testid="stSidebarContent"]{{
    padding:1.25rem 1rem!important;overflow-y:auto!important;height:100vh!important
}}
/* 日历弹窗 */
div[data-baseweb="popover"]{{z-index:99999!important;position:fixed!important}}
div[data-baseweb="calendar"]{{z-index:99999!important}}
section[data-testid="stSidebar"] [data-testid="stSidebarContent"]{{
    padding:1.25rem 1rem!important
}}
section[data-testid="stSidebar"] h3{{
    font-size:.85rem!important;font-weight:600!important;
    color:var(--text)!important;margin:.25rem 0 .35rem!important
}}
section[data-testid="stSidebar"] hr{{margin:.5rem 0!important;border-color:var(--border)!important}}
section[data-testid="stSidebar"] .stButton>button{{
    border-radius:8px!important;font-size:.82rem!important;padding:.35rem .75rem!important
}}
section[data-testid="stSidebar"] .stButton>button[kind="primary"]{{
    background:var(--accent)!important;color:#fff!important;border:none!important
}}

/* ── 主区 ── */
section[data-testid="stMain"]{{
    margin-left:var(--sb)!important;width:calc(100vw - var(--sb))!important;
    max-width:calc(100vw - var(--sb))!important;background:var(--bg)!important
}}
section[data-testid="stMain"] .block-container,
section[data-testid="stMain"] [data-testid="stMainBlockContainer"]{{
    max-width:calc(100vw - var(--sb))!important;width:100%!important;
    padding:0 1.5rem 0!important;margin:0!important;
    height:100vh!important;max-height:100vh!important;
    overflow-y:auto!important;overflow-x:hidden!important;
    box-sizing:border-box!important;
    -webkit-overflow-scrolling:touch
}}

/* ── 顶栏（固定，主区用 padding-top 让出空间） ── */
.topbar{{
    position:fixed!important;top:0!important;left:var(--sb)!important;
    width:calc(100vw - var(--sb))!important;height:var(--top)!important;
    background:var(--surface)!important;border-bottom:1px solid var(--border)!important;
    z-index:250!important;display:flex!important;align-items:center!important;
    justify-content:center!important;pointer-events:none!important
}}
.topbar span{{pointer-events:auto!important}}
.topbar span{{font-size:.9rem;font-weight:600;color:var(--text)}}

/* ── 对话区（滚动由主区 block-container 承担） ── */
.chat-area{{padding:0!important;margin:0!important;width:100%!important}}
.chat-area [data-testid="stVerticalBlockBorderWrapper"]{{
    width:100%!important;max-width:var(--cw)!important;margin:0 auto!important;
    border:none!important;background:transparent!important;
    box-shadow:none!important;padding:0!important;overflow:visible!important;
    height:auto!important;max-height:none!important
}}

/* ── 消息 ── */
.user-msg{{display:flex;justify-content:flex-end;margin:1.25rem 0 .75rem;max-width:var(--cw);margin-left:auto;margin-right:auto}}
.user-msg .bubble{{
    background:#e8e8e8;color:var(--text);padding:.6rem 1rem;
    border-radius:14px 14px 4px 14px;max-width:72%;font-size:.94rem;line-height:1.5
}}
.ai-msg{{margin:.5rem auto 1.25rem;max-width:var(--cw)}}
.ai-msg .label{{font-size:.78rem;color:var(--sub);margin-bottom:.35rem}}
.ai-msg .body{{font-size:.94rem;line-height:1.7;color:var(--text)}}
.ai-msg .body h3{{font-size:1rem;font-weight:600;margin:.8rem 0 .35rem}}
.ai-msg .body p{{margin:.3rem 0}}
.ai-msg .body ul{{margin:.2rem 0 .4rem 1rem}}
.ai-msg .body hr{{border:none;border-top:1px solid var(--border);margin:.7rem 0}}
.ai-msg .time{{font-size:.73rem;color:#b0b0b0;margin-top:.4rem}}

/* ── 追问 ── */
.followup{{
    display:inline-block;margin:.2rem 0 .8rem;font-size:.86rem;
    color:var(--accent);padding:.45rem .8rem;border-radius:12px;
    background:var(--accent-light);border:1px solid #d4e2fc;max-width:var(--cw);
    margin-left:auto;margin-right:auto
}}

/* 表单固定后，原占位容器高度清零（避免中间留白） */
section[data-testid="stMain"] [data-testid="stElementContainer"]:has([data-testid="stForm"]),
section[data-testid="stMain"] [data-testid="element-container"]:has([data-testid="stForm"]) {{
    height:0!important;min-height:0!important;margin:0!important;padding:0!important;
    overflow:visible!important;border:none!important;background:transparent!important
}}

/* ── 底部输入栏：固定整个聊天表单 ── */
section[data-testid="stMain"] [data-testid="stForm"] {{
    position:fixed!important;bottom:0!important;left:var(--sb)!important;
    width:calc(100vw - var(--sb))!important;max-width:calc(100vw - var(--sb))!important;
    z-index:9999!important;margin:0!important;
    display:flex!important;justify-content:center!important;
    padding:.5rem 1.5rem 1.1rem!important;
    background:linear-gradient(0deg,var(--bg) 70%,transparent)!important;
    border:none!important;box-sizing:border-box!important
}}
section[data-testid="stMain"] [data-testid="stForm"] > div {{
    width:100%!important;max-width:var(--cw)!important;
    border:1px solid var(--border)!important;border-radius:16px!important;
    background:var(--surface)!important;padding:.55rem .85rem .45rem!important;
    box-shadow:0 2px 16px rgba(0,0,0,.06)!important;box-sizing:border-box!important
}}
section[data-testid="stMain"] [data-testid="stForm"] input {{
    border:none!important;box-shadow:none!important;font-size:.94rem!important
}}
section[data-testid="stMain"] [data-testid="stForm"] .stButton>button {{
    border-radius:14px!important;font-size:.8rem!important;min-height:1.85rem!important
}}
section[data-testid="stMain"] [data-testid="stForm"] .stButton>button[kind="primary"] {{
    background:var(--accent)!important;color:#fff!important;border:none!important
}}
/* 占位标记不占空间 */
#chat-input-marker{{display:none!important;height:0!important;margin:0!important;padding:0!important}}

/* ── 欢迎 ── */
.hero{{text-align:center;padding:8vh 1rem 2rem;max-width:var(--cw);margin:0 auto}}
.hero h2{{font-size:1.8rem;font-weight:600;color:var(--text);margin:0}}
.hero p{{font-size:.95rem;color:var(--sub);margin:.4rem 0 1.5rem}}
/* 建议按钮：chip 风格 */
div[data-testid="stMain"] [data-testid="stHorizontalBlock"] .stButton>button{{
    background:var(--surface)!important;border:1px solid var(--border)!important;
    border-radius:20px!important;padding:.5rem 1rem!important;
    font-size:.84rem!important;color:var(--text)!important;
    height:auto!important;min-height:2.2rem!important;
    white-space:nowrap!important;overflow:hidden!important;text-overflow:ellipsis!important
}}
div[data-testid="stMain"] [data-testid="stHorizontalBlock"] .stButton>button:hover{{
    border-color:var(--accent)!important;color:var(--accent)!important
}}

/* ── 计划详情 ── */
.plan-header{{font-size:1.05rem;font-weight:600;color:#1a7a2e;text-align:center;margin:.6rem 0}}
.plan-day{{margin:.6rem 0 0;font-size:.92rem;font-weight:600;color:#2563eb}}
.plan-day+div{{font-size:.85rem;color:var(--sub)}}
.attraction-box{{
    background:var(--surface);border:1px solid var(--border);border-radius:10px;
    padding:.65rem .85rem;margin:.35rem 0;font-size:.9rem
}}
.budget-row{{display:flex;gap:.6rem;margin:.5rem 0;flex-wrap:wrap}}
.budget-chip{{
    background:#fef9e7;border-radius:8px;padding:.25rem .7rem;font-size:.84rem
}}
</style>""", unsafe_allow_html=True)


# ═══════════════════════ 初始化 ═══════════════════════
@st.cache_resource
def get_planner(_version: str = ""):
    from config import CONFIG
    from agents.planner import TripPlanner
    llm = CONFIG.create_llm()
    chk = CONFIG.create_checkpointer()
    p = TripPlanner(llm)
    asyncio.run(p.build(chk))
    return p

if "messages" not in st.session_state: st.session_state.messages = []
if "tid" not in st.session_state: st.session_state.tid = f"s-{uuid.uuid4().hex[:8]}"
if "plan_data" not in st.session_state: st.session_state.plan_data = None
if "fast" not in st.session_state: st.session_state.fast = True
if "pending" not in st.session_state: st.session_state.pending = None

# ═══════════════════════ 侧边栏 ═══════════════════════
with st.sidebar:
    st.markdown("### 旅行参数")
    city = st.text_input("目的地", placeholder="杭州、成都、三亚…")
    c1, c2 = st.columns(2)
    sd = st.date_input("出发日期", date.today())
    ed = st.date_input("返程日期", date.today() + timedelta(days=2))
    if sd and ed >= sd:
        st.caption(f"📅 共 **{(ed - sd).days + 1}** 天")

    st.markdown("---"); st.caption("交通方式")
    transport = []
    for o in ["公共交通","自驾","打车","骑行","步行"]:
        if st.checkbox(o, key=f"t_{o}"): transport.append(o)

    st.markdown("---"); st.caption("住宿偏好")
    hotel = st.selectbox("住宿", ["不限","经济型","中档型","豪华型","民宿","青旅"], label_visibility="collapsed")
    hotel = "" if hotel == "不限" else hotel

    st.markdown("---"); st.caption("旅行偏好")
    prefs = []
    for o in ["自然风光","历史文化","美食探店","休闲度假","艺术展览","购物逛街","亲子乐园"]:
        if st.checkbox(o, key=f"p_{o}"): prefs.append(o)

    st.markdown("---")
    st.checkbox("快速模式", value=st.session_state.fast, key="fast_cb",
                help="并行预取+流式合成，约5-8秒", on_change=lambda: setattr(st.session_state, "fast", st.session_state.fast_cb))
    if st.button("开始规划", type="primary", use_container_width=True):
        if city.strip() and ed >= sd:
            days = (ed - sd).days + 1
            parts = [f"{city}{days}日游",
                     f"{sd.strftime('%Y年%m月%d日')}-{ed.strftime('%Y年%m月%d日')}"]
            if prefs: parts.append(f"喜欢{'、'.join(prefs)}")
            if hotel: parts.append(f"住宿偏好{hotel}")
            if transport: parts.append(f"交通方式偏好{'、'.join(transport)}")
            st.session_state.pending = "，".join(parts) + "，中等预算"
    if st.button("清空对话", use_container_width=True):
        st.session_state.messages = []
        st.session_state.plan_data = None
        st.session_state.tid = f"s-{uuid.uuid4().hex[:8]}"
        st.rerun()

    # 今日 API 用量
    from monitor import get_counter
    c = get_counter(st.session_state.tid)
    st.markdown("---")
    st.caption(f"📊 API: {c.call_count}次 · ¥{c.total_cost:.3f} / ¥{c.daily_budget}")

# ═══════════════════════ 健康检查 ═══════════════════════
if st.query_params.get("health") == "1":
    import asyncio as _aio
    from prod import health_check
    st.json(_aio.run(health_check()))
    st.stop()

# ═══════════════════════ 核心函数 ═══════════════════════

def _is_qa(text: str) -> bool:
    qa = ["攻略","推荐","怎么","多少","预约","值得","好吃","必吃","必去","门票","开放时间","交通"]
    plan = ["日游","天游","规划","行程","安排","帮我","生成"]
    return any(k in text for k in qa) and not any(k in text for k in plan) and len(text) <= 30

def _followup(prompt: str, plan: dict | None) -> str | None:
    import random
    if plan and plan.get("city") and plan.get("days"):
        c = plan["city"]
        pool = [
            f"需要我给你整理一份{c}的每日地铁乘车路线、预约入口和早晚穿衣建议吗？",
            f"要不要我把{c}的美食单独拉一张必吃清单（含人均价格和招牌菜）？",
            f"需要给{c}行程加一组人均预算拆分明细吗？",
            f"想了解{c}这几天的实时路况和限行信息吗？",
        ]
        return random.choice(pool)
    return None

def _run(prompt_text: str, fast: bool):
    # ═══ 生产环境：请求队列 + 安全校验 ═══
    from security import validate_input, sanitize_input, check_rate_limit

    # 请求队列检查
    from prod import get_request_queue, ERROR_MESSAGES
    rq = get_request_queue()
    if rq.waiting >= 15:
        st.session_state.messages.append({
            "role": "ai", "text": ERROR_MESSAGES["queue_full"], "body": "", "plan": None,
            "status": "", "time": "",
        })
        st.rerun()
        return

    # 输入清洗
    prompt_text = sanitize_input(prompt_text)

    # 越狱检测
    ok, err_msg = validate_input(prompt_text)
    if not ok:
        st.session_state.messages.append({"role": "ai", "text": f"⚠️ {err_msg}", "body": "", "plan": None, "status": "", "time": ""})
        st.rerun()
        return

    # 速率限制
    allowed, limit_msg = check_rate_limit(st.session_state.tid)
    if not allowed:
        st.session_state.messages.append({"role": "ai", "text": f"⏱️ {limit_msg}", "body": "", "plan": None, "status": "", "time": ""})
        st.rerun()
        return

    # 日预算检查
    from monitor import get_counter
    counter = get_counter(st.session_state.tid)
    if not counter.within_budget():
        st.session_state.messages.append({
            "role": "ai",
            "text": f"💰 今日 API 预算已用完（¥{counter.daily_budget}）。请明天再试。",
            "body": "", "plan": None, "status": "", "time": "",
        })
        st.rerun()
        return

    planner = get_planner(_CACHE_VERSION)
    st.session_state.messages.append({"role": "user", "text": prompt_text})

    # 补日期
    import re
    ctx = prompt_text
    m = re.search(r'(\d+)\s*[日天]', prompt_text)
    if m and not re.search(r'\d{4}[-年]\d{1,2}[-月]\d{1,2}', prompt_text):
        today = date.today()
        d = int(m.group(1) or 1)
        ctx = f"{prompt_text}，{today.strftime('%Y年%m月%d日')}-{(today + timedelta(days=d - 1)).strftime('%Y年%m月%d日')}"

    # 多目的地对比检测
    import re as _cmp_re
    is_compare = bool(_cmp_re.search(r"(和|与|跟|VS|vs|对比|比较|哪个|还是).*([一-龥]{2,3})", prompt_text)) and len(_cmp_re.findall(r"[一-龥]{2,3}", prompt_text)) >= 2
    if is_compare and not _cmp_re.search(r"\d+[日天]", prompt_text):
        with st.spinner("⚡ 正在对比两个城市..."):
            result = asyncio.run(planner.plan_compare(ctx))
        st.session_state.messages.append({
            "role": "ai", "text": f"已生成 **{prompt_text}** 对比",
            "body": result, "plan": None, "status": "双城对比", "time": ""
        })
        fup = _followup(prompt_text, None)
        if fup: st.session_state.messages.append({"role": "ai", "text": fup, "body": "", "plan": None, "status": "", "time": ""})
        st.rerun()
        return

    # Q&A 检测 → RAG 直答
    if _is_qa(prompt_text) and len(st.session_state.messages) >= 3:
        from rag.retriever import search_knowledge
        rag = search_knowledge.invoke({"query": prompt_text, "city": ""})
        st.session_state.messages.append({"role": "ai", "text": rag, "body": rag, "plan": None, "status": "已查询知识库", "time": "RAG 检索"})
        fup = _followup(prompt_text, None)
        if fup: st.session_state.messages.append({"role": "ai", "text": fup, "body": "", "plan": None, "status": "", "time": ""})
        st.rerun()

    # 记忆上下文
    if len(st.session_state.messages) >= 3:
        prev = next((m for m in reversed(st.session_state.messages[:-1]) if m["role"] == "ai" and m.get("plan")), None)
        if prev and prev.get("plan"):
            p = prev["plan"]
            # 结构化摘要（比原始JSON更简洁，LLM更容易理解）
            prev_summary = (
                f"城市：{p.get('city','')} | "
                f"日期：{(p.get('start_date','') or '')[:10]} ~ {(p.get('end_date','') or '')[:10]} | "
                f"{len(p.get('days',[]))}日游\n"
            )
            for d in p.get("days", []):
                h = d.get("hotel") or {}
                attrs = [a.get('name','') for a in d.get("attractions", []) if a.get('name')]
                prev_summary += (
                    f"  Day{d.get('day_index',0)+1}: 酒店={h.get('name','?')} "
                    f"({h.get('type','')} {h.get('estimated_cost',0)}元/晚) | "
                    f"景点={' → '.join(attrs[:3])}\n"
                )
            prev_summary += f"总预算：{p.get('budget',{}).get('total',0)}元\n"
            ctx = (f"【对话背景】上一轮旅行计划摘要——\n{prev_summary}\n"
                   f"【用户新要求】{prompt_text}\n\n"
                   f"请基于上述计划进行修改，只调整用户要求的部分，保持城市、日期、天数、其他景点不变。")

    # 执行规划（实时流式展示思考过程）
    t0 = time.time()
    import re as _re
    stream_placeholder = st.empty()

    async def _collect_with_display(agen):
        buffer = []
        last = time.time()
        async for tok in agen:
            if isinstance(tok, str):
                buffer.append(tok)
                now = time.time()
                # 每 0.3s 刷新一次显示
                if now - last > 0.3:
                    text = "".join(buffer)
                    lines = text.split("\n")
                    thinking = [l.strip() for l in lines if l.strip().startswith(("\U0001f50d", "\U0001f4e1"))]
                    body = [l for l in lines if not l.strip().startswith(("\U0001f50d", "\U0001f4e1"))]
                    disp = ""
                    if thinking:
                        disp += "<div style='color:#8f959e;font-size:.85rem;margin-bottom:.5rem'>" + "<br>".join(thinking[-8:]) + "</div>"
                    if body:
                        disp += "<div style='line-height:1.7;white-space:pre-wrap'>" + "\n".join(body[-25:]) + "</div>"
                    if disp:
                        stream_placeholder.markdown(disp, unsafe_allow_html=True)
                    last = now
        return buffer

    if fast:
        tokens = asyncio.run(_collect_with_display(planner.plan_fast_stream(ctx)))
    else:
        tokens = asyncio.run(_collect_with_display(planner.stream(ctx, thread_id=st.session_state.tid)))
    elapsed = time.time() - t0
    full = "".join(tokens)
    stream_placeholder.empty()

    # Token 计数（估算：中文 ~1.5 chars/token，英文 ~4 chars/token）
    est_input_tokens = len(ctx) // 2  # 中文为主，约 2 chars/token
    est_output_tokens = len(full) // 2
    from monitor import get_counter
    counter = get_counter(st.session_state.tid)
    counter.record(
        model="qwen-turbo" if fast else "qwen3-max",
        input_tokens=est_input_tokens,
        output_tokens=est_output_tokens,
    )

    # 提取思考过程
    thinking_list = [t.strip() for t in tokens if isinstance(t, str) and t.strip().startswith(("\U0001f50d", "\U0001f4e1"))]
    thinking = " · ".join(thinking_list) if thinking_list else ""

    from render import parse_plan, format_plan_chat_markdown
    plan = parse_plan(full)

    # 空计划检测
    if plan:
        b = plan.get("budget", {})
        cname = plan.get("city", "")
        ds = plan.get("days", [])
        has_content = cname and b.get("total", 0) > 0 and any(
            d.get("hotel", {}).get("name") or any(a.get("name") for a in d.get("attractions", []))
            for d in ds
        )
        if not has_content: plan = None

    # 数据真实性校验 + 字段完整率
    if plan and fast:
        import re
        city_hint = re.search(r"([一-龥]{2,3})(?:市|日|游)", prompt_text)
        check_city = city_hint.group(1) if city_hint else plan.get("city", "")
        ok1, data_issues = planner.validate_plan_data(plan, check_city)
        ok2, comp_issues = planner.validate_completeness(plan)
        if not ok1 or not ok2:
            warns = []
            if not ok1:
                warns.append("⚠️ 数据真实性：\n" + "\n".join(f"- {i}" for i in data_issues[:2]))
            if not ok2:
                warns.append("⚠️ 字段完整率：\n" + "\n".join(f"- {i}" for i in comp_issues[:2]))
            existing = plan.get("overall_suggestions", "")
            plan["overall_suggestions"] = "\n\n".join(warns) + ("\n\n" + existing if existing else "")
            from monitor import logger
            for i in data_issues + comp_issues:
                logger.warning("plan_quality_issue", detail=i)

    if plan:
        body = format_plan_chat_markdown(plan)
        st.session_state.messages.append({
            "role": "ai", "text": f"已规划 **{cname} {len(ds)}日游**，预算约 **{b.get('total', 0):,}元**",
            "body": body, "plan": plan, "status": thinking or "已查询天气、酒店与景点", "time": f"{elapsed:.1f}s"
        })
        # 自动保存到历史计划向量库
        try:
            from rag.plan_history import get_history_store
            get_history_store().save(plan, prompt_text, st.session_state.tid)
        except Exception:
            pass
    else:
        st.session_state.messages.append({
            "role": "ai", "text": "抱歉，未能生成有效行程。请尝试在输入中包含具体日期和城市名。",
            "body": "", "plan": None, "status": thinking or "生成失败", "time": ""
        })

    fup = _followup(prompt_text, plan)
    if fup: st.session_state.messages.append({"role": "ai", "text": fup, "body": "", "plan": None, "status": "", "time": ""})
    st.session_state.plan_data = plan
    st.rerun()

# ═══════════════════════ 渲染函数 ═══════════════════════

def _render_messages():
    st.markdown('<div style="max-width:var(--cw);margin:0 auto">', unsafe_allow_html=True)
    for m in st.session_state.messages:
        if m["role"] == "user":
            st.markdown(f'<div class="user-msg"><div class="bubble">{m["text"]}</div></div>', unsafe_allow_html=True)
        else:
            if not m.get("body") and not m.get("plan") and not m.get("status"):
                st.markdown(f'<div class="followup">💬 {m["text"]}</div>', unsafe_allow_html=True)
            else:
                st.markdown(f'<div class="ai-msg"><div class="label">{m.get("status","")}</div><div class="body">', unsafe_allow_html=True)
                if m.get("body"):
                    st.markdown(m["body"])
                elif m.get("text"):
                    st.markdown(m["text"])
                if m.get("time"):
                    st.markdown(f'<div class="time">⏱ {m["time"]}</div>', unsafe_allow_html=True)
                st.markdown('</div></div>', unsafe_allow_html=True)
    st.markdown('</div>', unsafe_allow_html=True)

def _render_welcome():
    st.markdown("""
    <div class="hero">
        <h2>🧳 智能旅行助手</h2>
        <p>告诉我你想去哪，我帮你规划完整的行程方案</p>
    </div>
    """, unsafe_allow_html=True)
    # 可点击的建议按钮（Streamlit 原生，可靠触发）
    cols = st.columns(3)
    for i, (label, full_prompt) in enumerate(SUGGESTIONS):
        with cols[i % 3]:
            if st.button(label, key=f"sug_{i}", use_container_width=True):
                st.session_state.pending = full_prompt
                st.rerun()

def _render_input():
    """底部输入（CSS position:fixed 固定到视口底部）。"""
    st.markdown('<div id="chat-input-marker"></div>', unsafe_allow_html=True)
    with st.form("chat_form", clear_on_submit=True, border=False):
        c1, c2, c3 = st.columns([7, 1.2, 1])
        with c1:
            inp = st.text_input(
                "发消息",
                placeholder="描述旅行需求或追问调整… 回车发送",
                label_visibility="collapsed",
            )
        with c2:
            lbl = "⚡ 快速" if st.session_state.fast else "⏳ 标准"
            if st.form_submit_button(lbl):
                st.session_state.fast = not st.session_state.fast
        with c3:
            sent = st.form_submit_button("发送", type="primary")
        if sent and inp.strip():
            st.session_state.pending = inp.strip(); st.rerun()
        elif inp.strip():
            st.session_state.pending = inp.strip(); st.rerun()

def _inject_js():
    """对话区高度 + 同步底栏 left（侧栏收起时）+ 隐藏空 iframe。"""
    components.html(
        f"""
        <script>
        (function() {{
          var d = window.parent.document;
          var F = {SB_W};
          var _c = 0;

          function measureReserved() {{
            var top = d.querySelector('.topbar');
            var topH = top ? top.getBoundingClientRect().height : {TOP_H};
            var form = d.querySelector('section[data-testid="stMain"] [data-testid="stForm"]');
            var inpH = form ? form.getBoundingClientRect().height : {INPUT_H};
            return Math.ceil(topH + inpH + 16);
          }}

          function sw() {{
            var sb = d.querySelector('section[data-testid="stSidebar"]');
            if (!sb) return 0;
            var r = sb.getBoundingClientRect();
            return (r.width > 20 && r.left >= 0) ? r.width : 0;
          }}

          function hideIframes() {{
            d.querySelectorAll('iframe').forEach(function(fr) {{
              if (fr.title && fr.title.indexOf('components.html') >= 0) {{
                fr.style.cssText = 'display:none!important;height:0!important;width:0!important;border:0!important';
              }}
            }});
          }}

          function fixForm(s, mw) {{
            var form = d.querySelector('section[data-testid="stMain"] [data-testid="stForm"]');
            if (!form) return;
            form.style.setProperty('position', 'fixed', 'important');
            form.style.setProperty('bottom', '0', 'important');
            form.style.setProperty('left', s + 'px', 'important');
            form.style.setProperty('width', mw + 'px', 'important');
            form.style.setProperty('max-width', mw + 'px', 'important');
            form.style.setProperty('z-index', '9999', 'important');
          }}

          function scrollHost() {{
            return d.querySelector('section[data-testid="stMain"] .block-container')
                || d.querySelector('section[data-testid="stMain"] [data-testid="stMainBlockContainer"]');
          }}

          function auto() {{
            var b = scrollHost();
            if (!b) return;
            var n = b.querySelectorAll('.user-msg,.ai-msg,.followup,.hero').length;
            if (n === _c) return;
            _c = n;
            if (b.scrollHeight - b.scrollTop - b.clientHeight < 160) {{
              b.scrollTop = b.scrollHeight;
            }}
          }}

          function layout() {{
            hideIframes();
            var h = window.parent.innerHeight || 900;
            var w = window.parent.innerWidth || 1400;
            var s = sw();
            var mw = Math.max(400, w - s);
            var R = measureReserved();
            var topH = d.querySelector('.topbar');
            var topBarH = topH ? topH.getBoundingClientRect().height : {TOP_H};
            var form = d.querySelector('section[data-testid="stMain"] [data-testid="stForm"]');
            var inpH = form ? form.getBoundingClientRect().height : {INPUT_H};

            var sb = d.querySelector('section[data-testid="stSidebar"]');
            if (sb && s > 20) {{
              sb.style.width = s + 'px';
              sb.style.maxWidth = s + 'px';
              sb.style.position = 'fixed';
            }}
            var mn = d.querySelector('section[data-testid="stMain"]');
            if (mn) {{
              mn.style.marginLeft = s + 'px';
              mn.style.width = mw + 'px';
              mn.style.maxWidth = mw + 'px';
              mn.style.height = h + 'px';
              mn.style.overflow = 'hidden';
            }}
            var bc = scrollHost();
            if (bc) {{
              bc.style.maxWidth = mw + 'px';
              bc.style.width = mw + 'px';
              bc.style.height = h + 'px';
              bc.style.maxHeight = h + 'px';
              bc.style.overflowY = 'auto';
              bc.style.overflowX = 'hidden';
              bc.style.paddingTop = (topBarH + 8) + 'px';
              bc.style.paddingBottom = (inpH + 16) + 'px';
              bc.style.paddingLeft = '24px';
              bc.style.paddingRight = '24px';
              bc.style.boxSizing = 'border-box';
            }}

            d.documentElement.style.setProperty('--sb', s + 'px');
            d.documentElement.style.setProperty('--inp', (inpH + 12) + 'px');

            var bx = d.querySelector('.chat-area [data-testid="stVerticalBlockBorderWrapper"]');
            if (bx) {{
              bx.style.height = 'auto';
              bx.style.maxHeight = 'none';
              bx.style.overflow = 'visible';
            }}
            fixForm(s, mw);
          }}

          layout();
          auto();
          window.parent.addEventListener('resize', layout);
          setInterval(layout, 500);
          setInterval(auto, 400);
          new MutationObserver(layout).observe(d.body, {{ childList: true, subtree: true }});
        }})();
        </script>
        """,
        height=0,
    )

# ═══════════════════════ 主渲染 ═══════════════════════

# ★ 先处理 pending（避免二次 rerun 导致的闪烁）
if st.session_state.pending:
    p = st.session_state.pending; st.session_state.pending = None
    _run(p, st.session_state.fast)

# 顶栏（静态，不参与 rerun 闪烁）
st.markdown(f'<div class="topbar"><span>新对话 · 旅行规划</span></div>', unsafe_allow_html=True)

# 对话区
st.markdown('<div class="chat-area">', unsafe_allow_html=True)
with st.container(border=False):
    if st.session_state.messages:
        _render_messages()
    else:
        _render_welcome()
    st.markdown('<div id="chat-end" style="height:1px"></div>', unsafe_allow_html=True)
st.markdown('</div>', unsafe_allow_html=True)

# 输入栏
_render_input()
_inject_js()
