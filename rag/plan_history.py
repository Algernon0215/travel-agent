"""
历史旅行计划存储与语义检索 —— 自动保存每次生成的计划，支持"和上次差不多"类查询。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from langchain_community.embeddings import DashScopeEmbeddings
from langchain_community.vectorstores import Chroma
from langchain_core.documents import Document


class PlanHistoryStore:
    """历史计划向量库：存储 → 检索 → 注入上下文。

    每条计划的核心信息（城市、日期、偏好、预算）被向量化，
    用户可以自然语言检索历史计划（"上次杭州那个"）。
    """

    COLLECTION = "travel_plan_history"
    PERSIST_DIR = "storage/chroma_plan_history"

    def __init__(self):
        self.embeddings = DashScopeEmbeddings(
            model="text-embedding-v4",
            dashscope_api_key=self._api_key(),
        )
        self._vs = None

    @staticmethod
    def _api_key() -> str:
        import os
        from dotenv import load_dotenv
        load_dotenv(override=True)
        return os.getenv("DASHSCOPE_API_KEY", "")

    # ═══════════ 存储 ═══════════

    def save(self, plan: dict, user_input: str, thread_id: str = "") -> str:
        """将生成的计划存入向量库。

        Args:
            plan: 解析后的旅行计划 JSON
            user_input: 用户原始输入
            thread_id: 会话 ID（可选，用于按用户隔离）

        Returns:
            plan_id（可用于精确查询）
        """
        plan_id = f"plan_{int(time.time())}_{thread_id[:8] if thread_id else 'anon'}"

        # 结构化摘要文本（用于 embedding）
        summary = self._summarize(plan, user_input)
        metadata = {
            "plan_id": plan_id,
            "thread_id": thread_id,
            "city": plan.get("city", ""),
            "start_date": (plan.get("start_date") or "")[:10],
            "end_date": (plan.get("end_date") or "")[:10],
            "days": len(plan.get("days", [])),
            "budget_total": plan.get("budget", {}).get("total", 0),
            "raw_json": json.dumps(plan, ensure_ascii=False),
            "user_input": user_input[:500],
            "created_at": time.strftime("%Y-%m-%d %H:%M"),
        }

        vs = self._get_vs()
        vs.add_documents([Document(page_content=summary, metadata=metadata)])
        return plan_id

    # ═══════════ 检索 ═══════════

    def search(self, query: str, k: int = 3) -> list[dict]:
        """语义检索历史计划。

        Args:
            query: 用户当前问题（如 "和上次杭州一样"）
            k: 返回 Top-K 条

        Returns:
            [{"plan": {...}, "score": 0.85, "summary": "..."}, ...]
        """
        vs = self._get_vs()
        try:
            docs = vs.similarity_search_with_score(query, k=k)
        except Exception:
            return []

        results = []
        for doc, score in docs:
            try:
                plan = json.loads(doc.metadata.get("raw_json", "{}"))
            except json.JSONDecodeError:
                plan = {}

            results.append({
                "plan": plan,
                "score": round(float(score), 3),
                "city": doc.metadata.get("city", ""),
                "budget": doc.metadata.get("budget_total", 0),
                "days": doc.metadata.get("days", 0),
                "created_at": doc.metadata.get("created_at", ""),
                "summary": doc.page_content,
            })
        return results

    # ═══════════ 上下文生成 ═══════════

    def build_context(self, query: str, k: int = 2) -> str:
        """检索历史计划并生成注入 LLM 的上下文文本。

        仅在用户 query 包含"上次/之前/历史/和XX一样"等关键词时调用。
        如果检索到高相关度的历史计划（score < 0.6 表示相似度高），
        返回带计划详情的上下文；否则返回空字符串。
        """
        results = self.search(query, k=k)
        if not results:
            return ""

        # 取最相关的 1 条
        best = results[0]
        p = best["plan"]
        if not p or not p.get("city"):
            return ""

        ctx = (
            f"## 用户历史计划（相关度最高的历史记录）\n"
            f"- 城市：{p.get('city', '')}\n"
            f"- 日期：{(p.get('start_date') or '')[:10]} ~ {(p.get('end_date') or '')[:10]}\n"
            f"- 天数：{len(p.get('days', []))} 天\n"
            f"- 预算：{p.get('budget', {}).get('total', 0)} 元\n"
            f"- 住宿偏好：{p.get('days', [{}])[0].get('hotel', {}).get('type', '未指定')}\n"
            f"- 原始需求：{best.get('summary', '')[:300]}\n"
            f"\n"
            f"用户当前请求引用了上述历史计划，请尽量复用历史计划中的偏好（城市、预算范围、酒店类型），"
            f"在此基础上按用户新要求进行调整。\n"
        )
        return ctx

    # ═══════════ 内部方法 ═══════════

    def _get_vs(self) -> Chroma:
        """懒加载向量存储"""
        if self._vs is None:
            self._vs = Chroma(
                collection_name=self.COLLECTION,
                embedding_function=self.embeddings,
                persist_directory=self.PERSIST_DIR,
            )
        return self._vs

    @staticmethod
    def _summarize(plan: dict, user_input: str) -> str:
        """将计划转为可检索的文本摘要"""
        city = plan.get("city", "")
        sd = (plan.get("start_date") or "")[:10]
        ed = (plan.get("end_date") or "")[:10]
        days = plan.get("days", [])
        budget = plan.get("budget", {})

        hotel_types = set()
        for d in days:
            h = d.get("hotel") or {}
            if h.get("type"):
                hotel_types.add(h["type"])

        attractions = []
        for d in days:
            for a in d.get("attractions", []):
                if a.get("name"):
                    attractions.append(a["name"])

        return (
            f"用户需求：{user_input}\n"
            f"城市：{city} | 日期：{sd} ~ {ed} | {len(days)}天\n"
            f"预算：{budget.get('total', 0)}元 "
            f"（景点{budget.get('total_attractions', 0)} + 酒店{budget.get('total_hotels', 0)} + 餐饮{budget.get('total_meals', 0)}）\n"
            f"酒店类型：{', '.join(hotel_types) if hotel_types else '未指定'}\n"
            f"景点：{', '.join(attractions[:5])}{'...' if len(attractions) > 5 else ''}"
        )


# ═══════════ 单例 ═══════════

_history_store: PlanHistoryStore | None = None


def get_history_store() -> PlanHistoryStore:
    global _history_store
    if _history_store is None:
        _history_store = PlanHistoryStore()
    return _history_store
