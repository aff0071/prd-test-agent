"""
双隔离向量库 RAG 管道 — ChromaDB + SentenceTransformer + BM25 混合检索。

检索增强流水线：
1. BM25 关键词检索（字面匹配） + 向量检索（语义匹配）→ 混合融合
2. 动态相似度阈值过滤低相关片段
3. 复杂需求自动拆分子问题分别检索
"""
from __future__ import annotations

import logging
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import chromadb
from chromadb.utils import embedding_functions

from config.settings import (
    EMBEDDING_MODEL,
    RAG_CHUNK_OVERLAP,
    RAG_CHUNK_SIZE,
    RAG_COLLECTION_NAME,
    RAG_DECOMPOSE_MIN_CHARS,
)

logger = logging.getLogger(__name__)

# ==========================================================================
# BM25 关键词检索器（纯 Python，零外部依赖）
# ==========================================================================

class BM25Retriever:
    """纯 Python BM25 关键词检索器。

    BM25 公式：
        score(D, Q) = Σ IDF(qi) * (f(qi,D) * (k1+1)) / (f(qi,D) + k1*(1-b+b*|D|/avgdl))

    中文处理：字符级 bigram 分词 + 单字回退
    英文处理：空白字符分词 + 小写化 + 去标点
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._docs: list[str] = []
        self._doc_ids: list[str] = []
        self._metadatas: list[dict[str, Any]] = []
        self._tokenized: list[list[str]] = []
        self._idf: dict[str, float] = {}
        self._avgdl: float = 0.0
        self._doc_freq: dict[str, int] = defaultdict(int)

    # ------------------------------------------------------------------
    # 索引构建
    # ------------------------------------------------------------------

    def index(
        self,
        documents: list[str],
        ids: list[str] | None = None,
        metadatas: list[dict[str, Any]] | None = None,
    ) -> None:
        """构建 BM25 索引。

        Args:
            documents: 文本列表
            ids: 可选的文档 ID 列表
            metadatas: 可选的元数据列表
        """
        self._docs = list(documents)
        self._doc_ids = list(ids) if ids else [str(i) for i in range(len(documents))]
        self._metadatas = list(metadatas) if metadatas else [{} for _ in documents]
        self._tokenized = [self._tokenize(doc) for doc in self._docs]

        # 计算文档频率 DF
        self._doc_freq.clear()
        for tokens in self._tokenized:
            seen: set[str] = set()
            for t in tokens:
                if t not in seen:
                    self._doc_freq[t] += 1
                    seen.add(t)

        # 计算 IDF
        N = len(self._docs)
        self._idf = {
            term: math.log((N - freq + 0.5) / (freq + 0.5) + 1.0)
            for term, freq in self._doc_freq.items()
        }

        # 平均文档长度
        total_len = sum(len(t) for t in self._tokenized)
        self._avgdl = total_len / max(N, 1)

        logger.info(
            "BM25 index built: %d docs, %d unique terms, avgdl=%.1f",
            N, len(self._idf), self._avgdl,
        )

    # ------------------------------------------------------------------
    # 检索
    # ------------------------------------------------------------------

    def search(self, query: str, top_k: int = 20) -> list[tuple[int, float]]:
        """BM25 检索，返回 [(doc_index, bm25_score), ...] 按分数降序排列。

        Args:
            query: 查询文本
            top_k: 返回数量

        Returns:
            [(文档索引, BM25 分数), ...] 按分数降序
        """
        if not self._docs:
            return []

        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []

        scores: list[float] = []
        avgdl = self._avgdl
        k1, b = self.k1, self.b

        for doc_tokens in self._tokenized:
            doc_len = len(doc_tokens)
            score = 0.0
            # 统计该文档中各 query term 的出现次数
            tf_map: dict[str, int] = defaultdict(int)
            for t in doc_tokens:
                tf_map[t] += 1

            for qt in query_tokens:
                idf = self._idf.get(qt, 0.0)
                if idf == 0.0:
                    continue
                tf = tf_map.get(qt, 0)
                numerator = tf * (k1 + 1.0)
                denominator = tf + k1 * (1.0 - b + b * doc_len / max(avgdl, 1.0))
                score += idf * numerator / max(denominator, 1e-10)
            scores.append(score)

        # 按分数降序排序
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        return [(idx, s) for idx, s in ranked if s > 0.0][:top_k]

    # ------------------------------------------------------------------
    # 分词器
    # ------------------------------------------------------------------

    def _tokenize(self, text: str) -> list[str]:
        """混合中英文分词：中文→字符bigram+单字回退，英文→小写词。

        中文"淘宝规则" → ["淘宝", "宝规", "规则", "淘", "宝", "规", "则"]
        英文"login password" → ["login", "password"]
        """
        if not text:
            return []
        tokens: list[str] = []

        # 按语言边界分割：CJK 字符 vs 其他
        cjk_ranges = [
            (0x4E00, 0x9FFF),   # CJK Unified
            (0x3400, 0x4DBF),   # CJK Extended A
            (0xF900, 0xFAFF),   # CJK Compatibility
            (0x3040, 0x309F),   # Hiragana
            (0x30A0, 0x30FF),   # Katakana
        ]

        def _is_cjk(ch: str) -> bool:
            cp = ord(ch)
            return any(lo <= cp <= hi for lo, hi in cjk_ranges)

        segments: list[tuple[bool, str]] = []  # [(is_cjk, text)]
        for ch in text:
            cjk = _is_cjk(ch)
            if segments and segments[-1][0] == cjk:
                segments[-1] = (cjk, segments[-1][1] + ch)
            else:
                segments.append((cjk, ch))

        for is_cjk, seg in segments:
            if is_cjk:
                # 字符 bigram
                for i in range(len(seg) - 1):
                    tokens.append(seg[i:i + 2])
                # 单字回退（确保单个字符也能匹配）
                for ch in seg:
                    tokens.append(ch)
            else:
                # 英文/数字：按非字母数字字符分割
                words = re.split(r'[^a-zA-Z0-9一-鿿]+', seg.lower())
                for w in words:
                    w = w.strip()
                    if w and len(w) >= 1:
                        tokens.append(w)

        return tokens


# ==========================================================================
# BasicRAG：双隔离向量库 + BM25 混合检索
# ==========================================================================

class BasicRAG:
    """双隔离向量库 RAG 管道，含 BM25+向量混合检索。

    内部维护两个 ChromaDB collection：
    - company_knowledge：存储 PRD、企业规范（doc_type="spec"）
    - history_cases：存储优质历史用例（doc_type="case"）

    search() 执行 BM25+向量混合检索 → RRF 融合 → 相似度阈值过滤。
    已确认用例（confirmed=True）的片段距离 ×0.95 获得排名加成。
    """

    _COLLECTION_MAP: dict[str, str] = {
        "spec": "company_knowledge",
        "case": "history_cases",
    }

    # 相似度阈值配置（余弦距离越小越相关，0.0=完全匹配 1.0=完全不相关）
    DEFAULT_SIM_THRESHOLD: float = 0.75   # 高于此距离的片段被过滤
    MIN_SIM_THRESHOLD: float = 0.40       # 最低阈值下限
    MAX_SIM_THRESHOLD: float = 0.95       # 最高阈值上限

    # BM25 参数
    BM25_K1: float = 1.5
    BM25_B: float = 0.75

    # RRF 融合参数
    RRF_K: int = 60  # RRF 公式中的 k 值

    # 混合检索权重
    VECTOR_WEIGHT: float = 0.45  # 向量检索权重
    BM25_WEIGHT: float = 0.55    # BM25 权重

    # 复杂问题拆分阈值
    DECOMPOSE_MIN_CHARS: int = RAG_DECOMPOSE_MIN_CHARS  # 超过此长度的需求自动拆分子问题

    def __init__(
        self,
        persist_dir: str = "./chroma_db",
        chunk_size: int = RAG_CHUNK_SIZE,
        chunk_overlap: int = RAG_CHUNK_OVERLAP,
        collection_name: str = RAG_COLLECTION_NAME,
    ) -> None:
        self.chunk_size: int = chunk_size
        self.chunk_overlap: int = chunk_overlap
        self._client: chromadb.PersistentClient = chromadb.PersistentClient(
            path=persist_dir
        )
        self._embedding_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name=EMBEDDING_MODEL
        )
        self._collections: dict[str, Any] = {}
        for doc_type, col_name in self._COLLECTION_MAP.items():
            self._collections[doc_type] = self._client.get_or_create_collection(
                name=col_name,
                embedding_function=self._embedding_fn,
            )

        # BM25 索引（按 collection 分别构建）
        self._bm25: dict[str, BM25Retriever] = {}
        self._rebuild_all_bm25()

    # ------------------------------------------------------------------
    # BM25 索引管理
    # ------------------------------------------------------------------

    def _rebuild_bm25(self, doc_type: str) -> None:
        """重建指定 collection 的 BM25 索引。"""
        col = self._collections[doc_type]
        all_data = col.get(include=["documents", "metadatas"])
        docs = all_data.get("documents", [])
        ids = all_data.get("ids", [])
        metas = all_data.get("metadatas", [])
        if docs:
            bm25 = BM25Retriever(k1=self.BM25_K1, b=self.BM25_B)
            bm25.index(documents=docs, ids=ids, metadatas=metas)
            self._bm25[doc_type] = bm25
        else:
            self._bm25[doc_type] = BM25Retriever(k1=self.BM25_K1, b=self.BM25_B)

    def _rebuild_all_bm25(self) -> None:
        """重建所有 collection 的 BM25 索引。"""
        for doc_type in self._COLLECTION_MAP:
            self._rebuild_bm25(doc_type)

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    def add_documents(
        self,
        texts: list[str],
        metadatas: list[dict[str, Any]] | None = None,
        doc_type: str = "spec",
    ) -> int:
        """切片入库：将文本切片后写入指定 collection。入库后自动重建 BM25 索引。

        Args:
            texts: 待入库的文档文本列表
            metadatas: 与 texts 一一对应的元数据列表
            doc_type: "spec"（规范文档）或 "case"（历史用例）

        Returns:
            实际入库的切片总数

        Raises:
            ValueError: doc_type 不为 "spec" 或 "case"
        """
        if doc_type not in self._COLLECTION_MAP:
            raise ValueError(f"doc_type 必须为 'spec' 或 'case'，实际: {doc_type!r}")
        col: Any = self._collections[doc_type]

        all_chunks: list[str] = []
        all_metadatas: list[dict[str, Any]] = []
        all_ids: list[str] = []

        base_id: int = col.count()

        for i, text in enumerate(texts):
            chunks: list[str] = self._chunk_text(text)
            if not chunks:
                continue
            source_meta: dict[str, Any] = (
                metadatas[i] if metadatas and i < len(metadatas) else {}
            )
            if "source" not in source_meta:
                source_meta["source"] = "手动输入文本"
            for j, chunk in enumerate(chunks):
                all_chunks.append(chunk)
                all_metadatas.append({
                    "chunk_index": j,
                    "doc_id": f"doc_{base_id + i}",
                    **source_meta,
                })
                all_ids.append(f"doc_{base_id + i}_chunk_{j}")

        if all_chunks:
            col.add(documents=all_chunks, metadatas=all_metadatas, ids=all_ids)

        logger.info(
            "Added %d chunks from %d document(s) to %s",
            len(all_chunks), len(texts), self._COLLECTION_MAP[doc_type],
        )

        # 入库后重建 BM25 索引
        self._rebuild_bm25(doc_type)
        return len(all_chunks)

    def search(
        self,
        query: str,
        top_k: int = 5,
        use_knowledge: bool = True,
        use_history: bool = True,
        sim_threshold: float | None = None,
        decompose: bool | None = None,
    ) -> dict[str, Any]:
        """BM25+向量混合检索 → RRF 融合 → 相似度阈值过滤 → 返回 top_k。

        检索流程：
        1. 判断是否拆分复杂问题 → 多子查询分别检索
        2. 每个 collection：向量检索 top_k×2 + BM25 检索 top_k×2
        3. RRF 加权融合两路结果
        4. 相似度阈值过滤低相关片段
        5. 取前 top_k 条

        Args:
            query: 检索查询文本
            top_k: 最终返回数
            use_knowledge: 是否检索技术规范库
            use_history: 是否检索历史用例库
            sim_threshold: 余弦距离阈值（None→使用默认0.65）
            decompose: 是否拆分复杂问题（None→自动判断）

        Returns:
            ChromaDB query 格式的 dict：
            {ids, documents, metadatas, distances, search_info}
            其中 search_info 包含 {method, threshold, filtered_count, sub_queries}
        """
        threshold = sim_threshold if sim_threshold is not None else self.DEFAULT_SIM_THRESHOLD
        threshold = max(self.MIN_SIM_THRESHOLD, min(self.MAX_SIM_THRESHOLD, threshold))

        # 判断是否需要拆分子问题
        should_decompose = decompose
        if should_decompose is None:
            should_decompose = len(query) >= self.DECOMPOSE_MIN_CHARS

        sub_queries: list[str] = []
        if should_decompose:
            sub_queries = self._decompose_query(query)

        all_queries = sub_queries if sub_queries else [query]

        # 聚合所有子查询的检索结果
        all_ids: list[str] = []
        all_docs: list[str] = []
        all_metas: list[dict[str, Any]] = []
        all_dists: list[float] = []
        seen_ids: set[str] = set()

        for q in all_queries:
            ids, docs, metas, dists = self._hybrid_search_single(
                q, top_k * 2, use_knowledge, use_history
            )
            for i in range(len(ids)):
                if ids[i] in seen_ids:
                    continue
                seen_ids.add(ids[i])
                all_ids.append(ids[i])
                all_docs.append(docs[i])
                all_metas.append(metas[i])
                all_dists.append(dists[i])

        # 按距离升序取候选池，再经 LLM 重排 → 阈值过滤 → 返回 top_k
        if all_ids:
            combined = sorted(
                zip(all_dists, all_ids, all_docs, all_metas), key=lambda x: x[0]
            )
            top = combined[:max(top_k * 2, 10)]

            # LLM 重排（候选数超过 top_k 时启用）
            if len(top) > top_k:
                rerank_docs = [t[2] for t in top]
                rerank_metas = [t[3] for t in top]
                rerank_indices = self._llm_rerank(query, rerank_docs, rerank_metas, top_k)
                top = [top[i] for i in rerank_indices if i < len(top)]
                if len(top) > top_k:
                    top = top[:top_k]

            # 自适应阈值：候选不足时放宽，候选过剩时收紧
            adjusted_threshold = threshold
            if len(top) < top_k:
                adjusted_threshold = min(threshold + 0.12, self.MAX_SIM_THRESHOLD)
            elif len(top) > top_k * 3:
                adjusted_threshold = max(threshold - 0.08, self.MIN_SIM_THRESHOLD)

            # 阈值过滤（在重排之后，确保最终返回的都是高质量片段）
            top_ids = [t[1] for t in top]
            top_docs = [t[2] for t in top]
            top_metas = [t[3] for t in top]
            top_dists = [t[0] for t in top]
            f_ids, f_docs, f_metas, f_dists, filtered = self._apply_threshold_filter(
                top_ids, top_docs, top_metas, top_dists, adjusted_threshold
            )

            return {
                "ids": [f_ids],
                "documents": [f_docs],
                "metadatas": [f_metas],
                "distances": [f_dists],
                "search_info": {
                    "method": "hybrid_bm25_vector",
                    "threshold": adjusted_threshold,
                    "filtered_count": filtered,
                    "sub_queries": sub_queries,
                    "total_candidates": len(all_ids),
                },
            }

        # 无合格结果
        return {
            "ids": [[]],
            "documents": [[]],
            "metadatas": [[]],
            "distances": [[]],
            "search_info": {
                "method": "hybrid_bm25_vector",
                "threshold": threshold,
                "filtered_count": 0,
                "sub_queries": sub_queries,
                "total_candidates": 0,
            },
        }

    def add_file(self, file_path: str) -> int:
        """解析 PDF/DOCX 文件并存入 company_knowledge（spec）库。"""
        from core.parser import DocumentParser

        parser: DocumentParser = DocumentParser()
        text: str = parser.parse(file_path)
        doc_name: str = Path(file_path).name
        return self.add_documents([text], metadatas=[{"source": doc_name}])

    # ------------------------------------------------------------------
    # 混合检索核心（单查询）
    # ------------------------------------------------------------------

    def _hybrid_search_single(
        self,
        query: str,
        top_k: int,
        use_knowledge: bool,
        use_history: bool,
    ) -> tuple[list[str], list[str], list[dict[str, Any]], list[float]]:
        """对单个查询执行 BM25+向量混合检索并 RRF 融合。

        为每个启用的 collection 分别执行：
        1. 向量检索 → (id, cosine_distance)
        2. BM25 检索 → (id, bm25_score)
        3. RRF 融合两路排名 → 取 top_k
        """
        selected_collections: list[str] = []
        if use_knowledge:
            selected_collections.append("spec")
        if use_history:
            selected_collections.append("case")

        if not selected_collections:
            return [], [], [], []

        all_ids: list[str] = []
        all_docs: list[str] = []
        all_metas: list[dict[str, Any]] = []
        all_scores: list[float] = []  # RRF 融合分数
        seen: set[str] = set()

        for doc_type in selected_collections:
            col = self._collections[doc_type]

            # ----- 向量检索 -----
            vec_result = col.query(query_texts=[query], n_results=top_k)
            vec_ids = vec_result.get("ids", [[]])[0]
            vec_docs = vec_result.get("documents", [[]])[0]
            vec_metas_raw = vec_result.get("metadatas", [[]])[0]
            vec_dists = vec_result.get("distances", [[]])[0]

            vec_map: dict[str, tuple[str, dict, float]] = {}
            for i, vid in enumerate(vec_ids):
                if vid not in vec_map:
                    meta = dict(vec_metas_raw[i]) if i < len(vec_metas_raw) and vec_metas_raw[i] else {}
                    meta["collection"] = doc_type
                    dist = vec_dists[i] if i < len(vec_dists) else 1.0
                    if doc_type == "case" and meta.get("confirmed") is True:
                        dist *= 0.95
                    vec_map[vid] = (vec_docs[i] if i < len(vec_docs) else "", meta, dist)

            # ----- BM25 检索 -----
            bm25 = self._bm25.get(doc_type)
            bm25_map: dict[str, tuple[str, dict, float]] = {}
            if bm25 and bm25._docs:
                bm25_results = bm25.search(query, top_k=top_k)
                for doc_idx, bm25_score in bm25_results:
                    bid = bm25._doc_ids[doc_idx]
                    if bid not in bm25_map:
                        meta = dict(bm25._metadatas[doc_idx]) if doc_idx < len(bm25._metadatas) else {}
                        meta["collection"] = doc_type
                        bm25_map[bid] = (bm25._docs[doc_idx], meta, bm25_score)

            # ----- RRF 融合 -----
            # 向量排名（1-based，按余弦距离升序）
            vec_ranked = sorted(vec_map.items(), key=lambda x: x[1][2])
            vec_ranks: dict[str, int] = {vid: rank + 1 for rank, (vid, _) in enumerate(vec_ranked)}

            # BM25 排名（1-based，按分数降序）
            bm25_ranked = sorted(bm25_map.items(), key=lambda x: x[1][2], reverse=True)
            bm25_ranks: dict[str, int] = {bid: rank + 1 for rank, (bid, _) in enumerate(bm25_ranked)}

            # 合并计算 RRF 分数
            all_candidate_ids = set(vec_map.keys()) | set(bm25_map.keys())
            for cid in all_candidate_ids:
                if cid in seen:
                    continue
                rrf_score = 0.0
                if cid in vec_ranks:
                    rrf_score += self.VECTOR_WEIGHT / (self.RRF_K + vec_ranks[cid])
                if cid in bm25_ranks:
                    rrf_score += self.BM25_WEIGHT / (self.RRF_K + bm25_ranks[cid])

                if rrf_score > 0:
                    # 优先取向量结果的信息（含距离），补充 BM25 的 meta
                    if cid in vec_map:
                        doc, meta, _ = vec_map[cid]
                    else:
                        doc, meta, _ = bm25_map[cid]
                    seen.add(cid)
                    all_ids.append(cid)
                    all_docs.append(doc)
                    all_metas.append(meta)
                    all_scores.append(rrf_score)

        # 按 RRF 分数降序排序（高分=更相关）
        if all_ids:
            combined = sorted(
                zip(all_scores, all_ids, all_docs, all_metas),
                key=lambda x: x[0],
                reverse=True,
            )
            top = combined[:top_k]
            # 归一化 RRF 分数到 [0,1] 再转为伪距离（0=最佳匹配）
            max_s = top[0][0]
            min_s = top[-1][0]
            if max_s > min_s:
                pseudo_dists = [1.0 - (t[0] - min_s) / (max_s - min_s) for t in top]
            else:
                pseudo_dists = [0.0 for _ in top]
            return (
                [t[1] for t in top],
                [t[2] for t in top],
                [t[3] for t in top],
                pseudo_dists,
            )
        return [], [], [], []

    # ------------------------------------------------------------------
    # DeepSeek LLM 重排
    # ------------------------------------------------------------------

    def _llm_rerank(self, query: str, docs: list[str],
                    metas: list[dict], top_k: int) -> list[int]:
        """DeepSeek LLM 对混合召回片段做相关性精排。

        返回按相关性降序排列的文档索引列表（已去重，只保留最相关 top_k）。
        LLM 调用失败时兜底返回原始顺序。
        """
        if len(docs) <= top_k:
            return list(range(len(docs)))
        try:
            from core.llm_api import chat
            candidates = "\n".join(
                f"[{i}] {doc[:300]}" for i, doc in enumerate(docs)
            )
            prompt = (
                f"用户需求：{query[:500]}\n\n"
                f"候选文档（共{len(docs)}条）：\n{candidates}\n\n"
                f"请从中选出最相关的 {top_k} 条，按相关性从高到低排列。\n"
                f"排序原则：\n"
                f"1. 优先选包含具体规则、处罚标准、扣分/降权/屏蔽/封店等处罚措施、申诉条件的片段\n"
                f"2. 其次选包含判断条件、违规情形定义、情节分级（轻微/一般/严重）的片段\n"
                f"3. 同主题片段去重，保留信息更完整的那条\n"
                f"只返回 JSON 数组，如 [3,0,15,7,12]，不要任何解释。"
            )
            reply = chat([
                {"role": "system", "content": "你是信息检索专家，擅长判断文档与查询的相关性。只返回JSON数组。"},
                {"role": "user", "content": prompt},
            ], temperature=0.0)
            import json as _json
            reply = reply.strip()
            if reply.startswith("```"):
                lines = reply.split("\n")
                reply = "\n".join(lines[1:-1] if len(lines) > 2 else lines[1:])
            indices = _json.loads(reply)
            valid = [i for i in indices if isinstance(i, int) and 0 <= i < len(docs)]
            return valid[:top_k]
        except Exception:
            logger.warning("LLM rerank failed, falling back to original order")
            return list(range(min(top_k, len(docs))))

    # ------------------------------------------------------------------
    # 动态相似度阈值过滤
    # ------------------------------------------------------------------

    def _apply_threshold_filter(
        self, ids: list[str], docs: list[str],
        metas: list[dict], dists: list[float], threshold: float,
    ) -> tuple[list, list, list, list, int]:
        """相似度阈值过滤：剔除余弦距离高于阈值的低相关片段。

        Args:
            ids/docs/metas/dists: 待过滤的检索结果
            threshold: 余弦距离阈值（0.0-1.0，越小越严格）

        Returns:
            (filtered_ids, filtered_docs, filtered_metas, filtered_dists, removed_count)
        """
        if not ids:
            return ids, docs, metas, dists, 0
        kept_ids, kept_docs, kept_metas, kept_dists = [], [], [], []
        removed = 0
        for i in range(len(ids)):
            if dists[i] <= threshold:
                kept_ids.append(ids[i])
                kept_docs.append(docs[i])
                kept_metas.append(metas[i])
                kept_dists.append(dists[i])
            else:
                removed += 1
        if removed > 0:
            logger.info("Threshold filter (<=%.3f): removed %d, kept %d", threshold, removed, len(kept_ids))
        return kept_ids, kept_docs, kept_metas, kept_dists, removed

    # ------------------------------------------------------------------
    # 复杂问题拆分子查询
    # ------------------------------------------------------------------

    def _decompose_query(self, query: str) -> list[str]:
        """将复杂需求拆分为子主题列表，每个子主题独立检索。

        策略：基于自然段、编号列表、句号/换行等边界拆分；
        拆出 ≥3 字符且有实际内容的子句，保留原始 query 作为兜底。
        """
        sub_queries: list[str] = []

        # 策略1：按换行 + 编号拆分
        lines = query.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for line in lines:
            line = line.strip()
            if len(line) >= 10:
                sub_queries.append(line)

        # 策略2：如果按行拆分太少，按中文句号/问号拆
        if len(sub_queries) < 2:
            sentences = re.split(r'[。？?！!；;]', query)
            sub_queries = [s.strip() for s in sentences if len(s.strip()) >= 10]

        # 策略3：拆出的子句太多，只取前 5 个最长+原始 query
        if len(sub_queries) > 5:
            sub_queries = sorted(sub_queries, key=len, reverse=True)[:5]

        # 策略4：机械拆分不足时，调用 LLM 辅助拆分
        if len(sub_queries) <= 1:
            try:
                from core.llm_api import chat
                import json as _json
                prompt = (
                    "你是一个测试需求分析专家。请将以下需求拆分为3-5个具体子问题，"
                    "每个子问题聚焦一个方面（如：处罚标准、扣分规则、申诉流程、判断条件等）。"
                    "只返回JSON数组，如[\"子问题1\",\"子问题2\"]。\n\n"
                    f"需求：{query}"
                )
                reply = chat([
                    {"role": "system", "content": "你是测试需求分析专家，只返回JSON数组。"},
                    {"role": "user", "content": prompt},
                ], temperature=0.0)
                reply = reply.strip()
                if reply.startswith("```"):
                    lines = reply.split("\n")
                    reply = "\n".join(lines[1:-1] if len(lines) > 2 else lines[1:])
                llm_subs = _json.loads(reply)
                if isinstance(llm_subs, list) and len(llm_subs) > 1:
                    sub_queries = [s.strip() for s in llm_subs if isinstance(s, str) and len(s.strip()) >= 3]
                    logger.info("LLM decomposed query into %d sub-queries", len(sub_queries))
            except Exception:
                logger.warning("LLM decomposition failed, falling back to original query")

        # 每个子查询也包含原始主题上下文
        if len(sub_queries) <= 1:
            return [query]

        # 给每个子查询加上原需求的简短上下文前缀（前30字符）
        context_prefix = query[:60].strip()
        enriched = []
        for sq in sub_queries:
            if len(sq) < 30:
                enriched.append(f"{context_prefix} — {sq}")
            else:
                enriched.append(sq)

        logger.info("Query decomposed into %d sub-queries", len(enriched))
        return enriched

    # ------------------------------------------------------------------
    # 只读查询接口
    # ------------------------------------------------------------------

    def get_stats(self) -> dict[str, int]:
        """获取双库统计概览。"""
        result: dict[str, int] = {}
        for doc_type, col in self._collections.items():
            key_prefix = "company_knowledge" if doc_type == "spec" else "history_cases"
            all_data: dict[str, Any] = col.get(include=["metadatas"])
            all_ids: list[str] = all_data.get("ids", [])
            doc_bases: set[str] = {self._get_doc_base(id_) for id_ in all_ids}
            result[f"{key_prefix}_docs"] = len(doc_bases)
            result[f"{key_prefix}_chunks"] = len(all_ids)
        return result

    def list_documents(self, doc_type: str) -> list[dict[str, Any]]:
        """列出指定 collection 中所有唯一文档的摘要信息。"""
        if doc_type not in self._COLLECTION_MAP:
            raise ValueError(f"doc_type 必须为 'spec' 或 'case'，实际: {doc_type!r}")
        col: Any = self._collections[doc_type]
        all_data: dict[str, Any] = col.get(include=["metadatas", "documents"])
        all_ids: list[str] = all_data.get("ids", [])
        all_metadatas: list[dict[str, Any]] = all_data.get("metadatas", [])
        all_documents: list[str] = all_data.get("documents", [])

        doc_map: dict[str, dict[str, Any]] = {}
        for i, id_ in enumerate(all_ids):
            base: str = self._get_doc_base(id_)
            if base not in doc_map:
                meta: dict[str, Any] = (
                    all_metadatas[i] if all_metadatas and i < len(all_metadatas) and all_metadatas[i] else {}
                )
                doc_text: str = all_documents[i] if all_documents and i < len(all_documents) else ""
                doc_map[base] = {
                    "doc_id": base,
                    "source": meta.get("source", "未知来源"),
                    "summary": doc_text[:100] + ("…" if len(doc_text) > 100 else ""),
                    "date": meta.get("date", meta.get("upload_date", "—")),
                    "chunk_count": 1,
                }
            else:
                doc_map[base]["chunk_count"] += 1
        return list(doc_map.values())

    def get_document_content(self, doc_id: str, doc_type: str) -> str:
        """获取指定文档的所有切片按 chunk_index 排序拼接后的完整内容。"""
        if doc_type not in self._COLLECTION_MAP:
            raise ValueError(f"doc_type 必须为 'spec' 或 'case'，实际: {doc_type!r}")
        col: Any = self._collections[doc_type]
        all_data: dict[str, Any] = col.get(include=["metadatas", "documents"])
        all_ids: list[str] = all_data.get("ids", [])
        all_metadatas: list[dict[str, Any]] = all_data.get("metadatas", [])
        all_documents: list[str] = all_data.get("documents", [])

        chunks: list[tuple[int, str]] = []
        for i, id_ in enumerate(all_ids):
            if self._get_doc_base(id_) == doc_id:
                meta: dict[str, Any] = (
                    all_metadatas[i] if all_metadatas and i < len(all_metadatas) and all_metadatas[i] else {}
                )
                chunk_idx: int = meta.get("chunk_index", i)
                doc_text: str = all_documents[i] if all_documents and i < len(all_documents) else ""
                chunks.append((chunk_idx, doc_text))

        chunks.sort(key=lambda x: x[0])

        if doc_type == "case" and chunks:
            first_meta: dict[str, Any] = (
                all_metadatas[0] if all_metadatas and all_metadatas[0] else {}
            )
            if "answer" in first_meta:
                import json as _json
                return _json.dumps(
                    {"content": "\n\n".join(c[1] for c in chunks), "answer": first_meta["answer"]},
                    ensure_ascii=False, indent=2,
                )
        return "\n\n".join(c[1] for c in chunks)

    def delete_document(self, doc_id: str, doc_type: str = "spec") -> int:
        """删除指定文档及其所有切片（三种匹配策略）。删除后重建 BM25 索引。"""
        if doc_type not in self._COLLECTION_MAP:
            raise ValueError(f"doc_type must be 'spec' or 'case', got: {doc_type!r}")
        col = self._collections[doc_type]

        # 策略1：metadata.doc_id 精确匹配
        existing = col.get(where={"doc_id": doc_id})
        chunk_ids = existing.get("ids", [])
        if chunk_ids:
            col.delete(where={"doc_id": doc_id})
            logger.info("Deleted %d chunks by doc_id=%s from %s", len(chunk_ids), doc_id, self._COLLECTION_MAP[doc_type])
            self._rebuild_bm25(doc_type)
            return len(chunk_ids)

        # 策略2：ChromaDB 原始 ID
        try:
            existing = col.get(ids=[doc_id])
            chunk_ids = existing.get("ids", [])
            if chunk_ids:
                col.delete(ids=[doc_id])
                logger.info("Deleted doc by ChromaDB id=%s from %s", doc_id, self._COLLECTION_MAP[doc_type])
                self._rebuild_bm25(doc_type)
                return len(chunk_ids)
        except Exception:
            pass

        # 策略3：metadata.source 模糊匹配
        existing = col.get(where={"source": doc_id})
        chunk_ids = existing.get("ids", [])
        if chunk_ids:
            col.delete(where={"source": doc_id})
            logger.info("Deleted %d chunks by source=%s from %s", len(chunk_ids), doc_id, self._COLLECTION_MAP[doc_type])
            self._rebuild_bm25(doc_type)
            return len(chunk_ids)

        logger.warning("delete_document: no match for %r in %s", doc_id, self._COLLECTION_MAP[doc_type])
        return 0

    # ------------------------------------------------------------------
    # internal
    # ------------------------------------------------------------------

    def _chunk_text(self, text: str) -> list[str]:
        """将文本切分为固定大小的重叠窗口切片。"""
        chunks: list[str] = []
        start: int = 0
        text_len: int = len(text)
        while start < text_len:
            end: int = start + self.chunk_size
            chunk: str = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            start += self.chunk_size - self.chunk_overlap
        return chunks

    @staticmethod
    def _get_doc_base(chunk_id: str) -> str:
        """从 chunk ID 提取文档级标识（doc_N_chunk_M → doc_N）。"""
        return chunk_id.split("_chunk_")[0] if "_chunk_" in chunk_id else chunk_id

    @property
    def count(self) -> int:
        """返回所有 collection 中的切片总数。"""
        return sum(col.count() for col in self._collections.values())
