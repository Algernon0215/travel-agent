"""
RAG 知识库 Chroma 向量存储管理。
"""
from pathlib import Path

from langchain_community.embeddings import DashScopeEmbeddings
from langchain_community.vectorstores import Chroma
from langchain_core.documents import Document


class KnowledgeStore:
    """旅行知识库向量存储：建库、检索、增量同步。"""

    def __init__(self, data_dir: str = "data/knowledge",
                 persist_dir: str = "storage/chroma_knowledge",
                 collection_name: str = "travel_knowledge"):
        self.data_dir = Path(data_dir)
        self.persist_dir = persist_dir
        self.collection_name = collection_name
        self.embeddings = DashScopeEmbeddings(
            model="text-embedding-v4",
            dashscope_api_key=self._get_api_key(),  # ← DashScope 参数名不同
        )
        self._vectorstore = None

    @staticmethod
    def _get_api_key() -> str:
        import os
        from dotenv import load_dotenv
        load_dotenv(override=True)
        return os.getenv("DASHSCOPE_API_KEY", "")

    # ==================== 建库 ====================

    def build_index(self, chunk_size: int = 400, chunk_overlap: int = 50):
        """遍历 data_dir 下所有 .txt 文档，分块，向量化，持久化到 Chroma。

        Args:
            chunk_size: 分块大小（字符数），默认 400
            chunk_overlap: 相邻块之间的重叠字符数，默认 50
        """
        if not self.data_dir.exists():
            raise FileNotFoundError(f"知识库目录不存在: {self.data_dir}")

        docs = []
        for file_path in sorted(self.data_dir.rglob("*.txt")):
            text = file_path.read_text(encoding="utf-8")
            chunks = self._split_text(text, chunk_size, chunk_overlap)
            for i, chunk in enumerate(chunks):
                docs.append(Document(
                    page_content=chunk,
                    metadata={
                        "source": str(file_path.relative_to(self.data_dir)),
                        "city": file_path.parent.name,
                        "topic": file_path.stem,
                        "chunk_id": i,
                    }
                ))

        print(f"共 {len(docs)} 个文本块，来自 {len(set(d.metadata['source'] for d in docs))} 篇文档")

        self._vectorstore = Chroma.from_documents(
            documents=docs,
            embedding=self.embeddings,
            collection_name=self.collection_name,
            persist_directory=self.persist_dir,
        )
        print(f"向量库已持久化到: {self.persist_dir}")

    # ==================== 检索 ====================

    def get_vectorstore(self) -> Chroma:
        """获取已持久化的向量存储（不重新构建）。"""
        if self._vectorstore is None:
            self._vectorstore = Chroma(
                collection_name=self.collection_name,
                embedding_function=self.embeddings,
                persist_directory=self.persist_dir,
            )
        return self._vectorstore

    def search(self, query: str, k: int = 4, city: str = "") -> list[Document]:
        """检索 Top-K 相关文档，可按城市过滤。

        Args:
            query: 搜索关键词
            k: 返回文档数
            city: 可选的城市名（如"长沙"），过滤只返回该城市的文档
        """
        vs = self.get_vectorstore()
        search_kwargs: dict = {"k": k}
        if city:
            search_kwargs["filter"] = {"city": city}

        results = vs.similarity_search(query, **search_kwargs)

        # 去重（按 source + chunk_id）
        seen = set()
        unique = []
        for doc in results:
            key = (doc.metadata.get("source", ""), doc.metadata.get("chunk_id", -1))
            if key not in seen:
                seen.add(key)
                unique.append(doc)
        return unique[:k]

    # ==================== 内部方法 ====================

    @staticmethod
    def _split_text(text: str, chunk_size: int, overlap: int) -> list[str]:
        """按段落+长度分块，优先在段落边界切分。"""
        paragraphs = text.split("\n\n")
        chunks = []
        current = ""
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            if len(current) + len(para) < chunk_size:
                current += para + "\n"
            else:
                if current:
                    chunks.append(current.strip())
                current = para + "\n"
                # 如果单段超过 chunk_size，按句号切分
                while len(current) > chunk_size:
                    split_point = current[:chunk_size].rfind("。")
                    if split_point == -1:
                        split_point = chunk_size
                    chunks.append(current[:split_point + 1].strip())
                    current = current[split_point + 1 - overlap:] if split_point + 1 - overlap > 0 else current[split_point + 1:]
        if current.strip():
            chunks.append(current.strip())
        return chunks


# ==================== 单例 ====================

_store: KnowledgeStore | None = None

def get_knowledge_store() -> KnowledgeStore:
    global _store
    if _store is None:
        _store = KnowledgeStore()
    return _store


# ==================== CLI 建库入口 ====================

if __name__ == "__main__":
    store = KnowledgeStore()
    store.build_index()
