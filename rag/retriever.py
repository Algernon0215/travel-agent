"""
RAG 检索工具 —— 被 Planner Agent 作为 Tool 调用。
"""
from langchain_core.tools import tool

from rag.vector_store import get_knowledge_store


@tool
def search_knowledge(query: str, city: str = "") -> str:
    """从旅行知识库中检索攻略、美食、贴士、FAQ 等内容。

    适用场景:
      - 用户问景点的预约方式、门票价格、游览建议
      - 用户问当地美食推荐、餐厅选择
      - 用户问旅行注意事项、季节建议、交通贴士
      - 用户问\"XX值得去吗\"\"XX和XX哪个好\"等对比问题

    Args:
        query: 搜索关键词，如 \"橘子洲预约方式\"、\"长沙美食推荐\"、\"玉龙雪山索道价格\"
        city:  可选的城市名，如 \"长沙\"、\"北京\"。不传则搜索全部城市

    Returns:
        检索到的知识片段，含来源标注。未找到则返回提示文本。
    """
    store = get_knowledge_store()
    docs = store.search(query, k=4, city=city)

    if not docs:
        return f"未在知识库中找到关于 \"{query}\" 的相关内容"

    parts = []
    for doc in docs:
        source = doc.metadata.get("topic", "未知")
        city_name = doc.metadata.get("city", "")
        label = f"【{city_name} · {source}】" if city_name else f"【{source}】"
        parts.append(f"{label}\n{doc.page_content}")

    return "\n\n---\n\n".join(parts)
