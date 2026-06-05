"""
RAG 检索质量评估：Recall@K, MRR, Hit Rate
"""
from __future__ import annotations

from rag.vector_store import get_knowledge_store

# ═══════════════════════ 标注测试集 ═══════════════════════
# 每条：(查询, 期望命中的文档主题列表)
TEST_QUERIES = [
    # 长沙
    ("橘子洲需要预约吗", ["攻略_橘子洲", "FAQ_常见问题"]),
    ("岳麓山有什么好玩的", ["攻略_岳麓山"]),
    ("长沙有什么必吃的美食", ["FAQ_常见问题"]),
    # 成都
    ("大熊猫基地怎么去", ["攻略_大熊猫基地"]),
    ("成都火锅推荐", ["美食_必吃清单"]),
    ("成都市区有什么景点", ["攻略_市区景点"]),
    # 北京
    ("故宫门票多少钱", ["攻略_核心景点"]),
    ("北京烤鸭哪家好吃", ["美食_烤鸭涮肉"]),
    # 杭州
    ("西湖游玩攻略", ["攻略_西湖"]),
    ("杭州有什么好吃的", ["美食_杭帮菜"]),
    # 重庆
    ("重庆火锅推荐哪家", ["美食_火锅小面"]),
    ("重庆必去景点", ["攻略_市区景点"]),
    # 西安
    ("西安兵马俑怎么预约", ["攻略_核心景点"]),
    ("西安回民街有什么好吃的", ["美食_回民街洒金桥"]),
    # 三亚
    ("三亚海鲜去哪吃", ["美食_海鲜椰子鸡"]),
    ("三亚有什么海滩", ["攻略_景点海滩"]),
    # 丽江
    ("玉龙雪山索道多少钱", ["攻略_古城雪山"]),
    ("丽江有什么特色美食", ["美食_腊排骨菌子"]),
    # 上海
    ("上海外滩怎么去", ["攻略_地标景点"]),
    ("上海本帮菜推荐", ["美食_本帮菜小笼"]),
]


def evaluate(k_values: list[int] | None = None) -> dict:
    """运行评估，返回各项指标。

    Args:
        k_values: 要计算的 K 值列表，默认 [1, 2, 4]
    """
    if k_values is None:
        k_values = [1, 2, 4]

    store = get_knowledge_store()
    metrics = {f"Recall@{k}": 0 for k in k_values}
    metrics["MRR"] = 0
    metrics["Hit@1"] = 0
    total = len(TEST_QUERIES)
    details = []

    for query, expected_topics in TEST_QUERIES:
        docs = store.search(query, k=max(k_values))

        retrieved_topics = [d.metadata.get("topic", "") for d in docs]
        hit = any(t in retrieved_topics for t in expected_topics)

        # Recall@K
        for k in k_values:
            top_k_topics = retrieved_topics[:k]
            matched = sum(1 for t in expected_topics if t in top_k_topics)
            metrics[f"Recall@{k}"] += matched / len(expected_topics) if expected_topics else 0

        # MRR (Mean Reciprocal Rank)
        for rank, topic in enumerate(retrieved_topics, 1):
            if topic in expected_topics:
                metrics["MRR"] += 1.0 / rank
                break

        # Hit@1
        if retrieved_topics and retrieved_topics[0] in expected_topics:
            metrics["Hit@1"] += 1

        details.append({
            "query": query,
            "expected": expected_topics,
            "retrieved": retrieved_topics[:4],
            "hit": hit,
        })

    # 归一化
    for key in metrics:
        metrics[key] = round(metrics[key] / total, 4)

    metrics["total_queries"] = total
    metrics["details"] = details

    return metrics


def print_report(metrics: dict):
    """打印评估报告。"""
    print("=" * 60)
    print("RAG 检索质量评估报告")
    print("=" * 60)
    print(f"测试集: {metrics['total_queries']} 条查询")
    print()
    for k in [1, 2, 4]:
        print(f"  Recall@{k}:  {metrics[f'Recall@{k}']:.1%}")
    print(f"  MRR:        {metrics['MRR']:.1%}")
    print(f"  Hit@1:      {metrics['Hit@1']:.1%}")
    print()

    # 分级
    recall4 = metrics["Recall@4"]
    if recall4 >= 0.90:
        grade = "A (优秀)"
    elif recall4 >= 0.75:
        grade = "B (良好)"
    elif recall4 >= 0.60:
        grade = "C (及格)"
    else:
        grade = "D (需改进)"
    print(f"  综合等级: {grade}")

    # 未命中项
    misses = [d for d in metrics["details"] if not d["hit"]]
    if misses:
        print(f"\n  未命中 ({len(misses)} 条):")
        for m in misses:
            print(f"    Q: {m['query']}")
            print(f"       期望: {m['expected']}")
            print(f"       实际: {m['retrieved']}")
    else:
        print("\n  ✅ 全部命中!")


if __name__ == "__main__":
    metrics = evaluate()
    print_report(metrics)
