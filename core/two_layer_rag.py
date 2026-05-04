"""
两层漏斗 RAG 检索器 — 向量粗筛 + LLM 精排。

类比：图书馆管理员抱来 20 本相关书（粗筛），精读助手挑出最贴切的 5 本（精排）。

继承 BasicRAG，只重写 search() 方法——符合开闭原则，
上层调用者无需感知底层是单层还是双层检索。
"""

import json
import logging
from typing import Any

from config.prompts import PromptManager
from config.settings import RAG_COARSE_K, RERANK_TEMPERATURE
from core.rag_basic import BasicRAG
from core.llm_api import chat

logger = logging.getLogger(__name__)


class TwoLayerRAG(BasicRAG):
    """两层漏斗 RAG：继承 BasicRAG 向量检索，用 LLM 做二次精排。

    4 阶段流水线：
    ① 向量粗筛（父类 search，top_k=RAG_COARSE_K=20）
    ② LLM 精排（对候选文档按相关性排序）
    ③ 重建结果（按精排索引重建返回结构）
    ④ 兜底降级（LLM 失败时截取粗筛前 top_k 条）

    只重写 search()，其余方法（add_documents / add_file / count）全部复用父类。
    """

    def __init__(
        self,
        persist_dir: str = "./chroma_db",
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        collection_name: str = "documents",
    ) -> None:
        """初始化两层 RAG 检索器。

        Args:
            persist_dir: ChromaDB 持久化目录
            chunk_size: 文本切片窗口大小
            chunk_overlap: 相邻切片重叠字符数
            collection_name: 保留参数（兼容旧接口）
        """
        super().__init__(
            persist_dir=persist_dir,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            collection_name=collection_name,
        )

    # ---- 重写 search()：4 阶段漏斗 ----

    def search(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """两层漏斗检索：粗筛 → LLM 重排 → 重建 → 兜底。

        先调用父类 search 获取 top-20 粗筛候选，再用 LLM 精排选出 top_k。
        候选数不足 top_k 时直接返回粗筛结果，跳过 LLM 调用。

        Args:
            query: 检索查询文本
            top_k: 最终返回的文档数

        Returns:
            ChromaDB query 格式的 dict，精排后 distances 以排名序号替代
        """
        coarse: dict[str, Any] = super().search(query, top_k=RAG_COARSE_K)
        docs: list[str] = coarse.get("documents", [[]])[0]

        # 候选数不足，跳过 LLM 重排
        if len(docs) <= top_k:
            logger.info("粗筛 %d ≤ top_k=%d，跳过重排", len(docs), top_k)
            return coarse

        # 构建 prompt 并调用 LLM 重排
        try:
            reply: str = chat(
                self._build_rerank_messages(query, docs, top_k),
                temperature=RERANK_TEMPERATURE,
            )
            indices: list[int] = self._parse_indices(reply, len(docs), top_k)
            return self._rebuild(coarse, indices)
        except Exception as exc:
            # 兜底策略：LLM 失败时降级为粗筛前 top_k 条，保证系统可用
            logger.warning(
                "LLM 重排失败，降级为粗筛前 %d 条: %s", top_k, exc
            )
            return self._trim(coarse, top_k)

    # ---- 内部方法 ----

    def _build_rerank_messages(
        self, query: str, docs: list[str], top_k: int
    ) -> list[dict[str, str]]:
        """构建 LLM 重排 prompt（从 PromptManager 获取模板并填充）。

        Args:
            query: 原始查询文本
            docs: 粗筛候选文档列表
            top_k: 最终需要返回的文档数

        Returns:
            [{"role": "system", ...}, {"role": "user", ...}] 格式的 messages
        """
        candidates: str = "\n".join(
            f"[{i}] {doc[:200]}" for i, doc in enumerate(docs)
        )
        return PromptManager.get_messages(
            "rerank", query=query, candidates=candidates, top_k=top_k
        )

    def _parse_indices(
        self, reply: str, n_docs: int, top_k: int
    ) -> list[int]:
        """解析 LLM 返回的重排序索引列表，校验格式和范围。

        Args:
            reply: LLM 原始回复文本（期望为 JSON 数组如 [3, 0, 15, 7, 12]）
            n_docs: 候选文档总数
            top_k: 期望返回的索引数

        Returns:
            校验通过的整数索引列表

        Raises:
            ValueError: 格式错误或索引越界
        """
        reply = reply.strip()
        # 处理 ```json ... ``` 包裹
        if reply.startswith("```"):
            lines: list[str] = reply.split("\n")
            reply = "\n".join(lines[1:-1] if len(lines) > 2 else lines[1:])
        indices: list[int] = json.loads(reply)
        if not isinstance(indices, list) or not all(
            isinstance(i, int) for i in indices
        ):
            raise ValueError(f"格式错误: {reply}")
        for i in indices:
            if i < 0 or i >= n_docs:
                raise ValueError(
                    f"索引越界: {i}（共 {n_docs} 条候选）"
                )
        return indices[:top_k]

    def _rebuild(
        self, coarse: dict[str, Any], indices: list[int]
    ) -> dict[str, Any]:
        """按 LLM 精排索引重建与父类一致的返回结构。

        精排后原始余弦距离不再有参考意义，以排序序号替代（0 = 最相关）。

        Args:
            coarse: 父类 search() 返回的粗筛结果
            indices: LLM 精排后的文档索引列表

        Returns:
            重建后的 ChromaDB query 格式 dict
        """
        ids: list[str] = coarse["ids"][0]
        docs: list[str] = coarse["documents"][0]
        metas: list[dict[str, Any]] = (
            coarse["metadatas"][0] if coarse["metadatas"] else []
        )
        return {
            "ids": [[ids[i] for i in indices]],
            "documents": [[docs[i] for i in indices]],
            "metadatas": [
                [
                    metas[i] if i < len(metas) else {}
                    for i in indices
                ]
            ],
            # 精排后原始距离不可用，以排名序号替代（0 = 最相关）
            "distances": [[float(r) for r in range(len(indices))]],
        }

    def _trim(
        self, coarse: dict[str, Any], top_k: int
    ) -> dict[str, Any]:
        """兜底策略：直接截取粗筛结果的前 top_k 条。

        Args:
            coarse: 父类 search() 返回的粗筛结果
            top_k: 截取条数

        Returns:
            截取后的结果 dict
        """

        def take(lst: list[Any]) -> list[Any]:
            return lst[:top_k] if lst else []

        return {
            "ids": [take(coarse["ids"][0])],
            "documents": [take(coarse["documents"][0])],
            "metadatas": [
                take(coarse["metadatas"][0])
                if coarse["metadatas"]
                else []
            ],
            "distances": [take(coarse["distances"][0])],
        }


# ---------------------------------------------------------------------------
# 自测
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile

    print("=" * 50)
    print("TwoLayerRAG 自测")
    print("=" * 50)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        rag: TwoLayerRAG = TwoLayerRAG(persist_dir=tmpdir)
        rag.add_documents([
            "登录功能测试要点：正常账号密码登录、密码错误提示、"
            "账号不存在提示、连续5次失败锁定、验证码刷新机制。",
            "测试用例设计方法：等价类划分、边界值分析、场景法、错误推测法。",
            "性能测试关注：QPS、响应时间P99、CPU和内存使用率、DB连接池耗尽。",
            "安全测试检查项：SQL注入、XSS跨站脚本、CSRF Token、密码加密存储。",
            "自动化测试框架：Selenium(Web UI)、pytest(单元)、Locust(压力)、Appium(移动端)。",
        ])
        print(f"已入库 {rag.count} 条文档")

        results: dict[str, Any] = rag.search("如何测试登录功能？", top_k=3)
        docs: list[str] = results["documents"][0]

        print(f"\n重排后结果数: {len(docs)}")
        print(f"距离分数（排序序号）: {results['distances'][0]}")
        for rank, doc in enumerate(docs, 1):
            preview: str = doc[:60].replace("\n", " ")
            print(f"  [{rank}] {preview}...")
        print("\n自测完成！")
