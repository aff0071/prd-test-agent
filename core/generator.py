"""
测试用例生成器 — RAG 检索 + LLM 调用 → 完整的用例生成流水线。

类比：RAG 是"翻课本"，LLM 是"出卷老师"，Generator 是"课代表"——
课代表收到需求后，翻课本找相关内容，交给出卷老师编成考卷。
"""

import json
import logging
import re
from typing import Any, Generator

from config.prompts import PromptManager
from config.settings import GENERATOR_TEMPERATURE, RAG_TOP_K
from core.rag_basic import BasicRAG
from core.llm_api import chat, stream_chat

logger = logging.getLogger(__name__)


class TestCaseGenerator:
    """测试用例生成器：需求 → RAG 检索 → LLM 生成 → 结构化用例。

    6 步流水线：
    ① RAG 检索 → ② 拼接参考上下文 → ③ 构建 messages
    → ④ 调用 LLM → ⑤ 解析 JSON → ⑥ 返回列表

    JSON 解析失败时自动重试一次 LLM 调用。
    """

    def __init__(self, rag: BasicRAG) -> None:
        """注入 BasicRAG 实例，用于需求相关的知识检索。

        Args:
            rag: BasicRAG 或其子类（如 TwoLayerRAG）实例
        """
        self._rag: BasicRAG = rag
        self._last_search_results: dict[str, Any] | None = None

    # ------------------------------------------------------------------
    # 核心流水线
    # ------------------------------------------------------------------

    def generate(
        self,
        requirement_text: str,
        use_knowledge: bool = True,
        use_history: bool = True,
        sim_threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        """执行完整生成流水线，返回结构化测试用例列表。

        Args:
            requirement_text: 用户输入的需求描述文本
            use_knowledge: 是否检索企业规范库
            use_history: 是否检索历史用例库
            sim_threshold: 相似度阈值（None→使用RAG默认值）

        Returns:
            用例字典列表，每条含 title/steps/expected_result/priority
        """
        # ① RAG 检索最相关的知识片段
        results: dict[str, Any] = self._rag.search(
            requirement_text,
            top_k=RAG_TOP_K,
            use_knowledge=use_knowledge,
            use_history=use_history,
            sim_threshold=sim_threshold,
            decompose=True,
        )
        self._last_search_results = results  # 保存供 UI 溯源展示
        documents: list[str] = results.get("documents", [[]])[0]

        # ② 拼接"参考上下文"字符串，每条前加编号
        if documents:
            context_parts: list[str] = [
                f"【参考知识{i}】{doc}" for i, doc in enumerate(documents, 1)
            ]
            context_str: str = "\n".join(context_parts)
        else:
            context_str = "（无相关参考知识）"

        # ③ 构建 messages（system + user）
        messages: list[dict[str, str]] = self._build_messages(
            requirement_text, context_str
        )

        # ④ 调用 LLM 生成用例（低温保证格式稳定）
        reply: str = chat(messages, temperature=GENERATOR_TEMPERATURE)

        # ⑤ + ⑥ 解析 JSON，失败则重试一次
        cases: list[dict[str, Any]] = self._parse_with_retry(reply, messages)

        # 核查-补召回-重生成闭环
        fact_result = self.verify_against_context(cases)
        failed_cases = [r for r in fact_result.get("results", []) if r.get("verdict") == "fail"]
        if not fact_result.get("overall_pass", True) or failed_cases:
            # 构造补召回查询
            parts: list[str] = []
            for fc in failed_cases:
                ci = fc.get("case_index", -1)
                er = cases[ci].get("expected_result", "") if 0 <= ci < len(cases) else ""
                parts.append(f"{fc.get('title', '')} {er[:100]}")
            supplemental_query = "以下场景需要补充知识：" + " | ".join(parts)

            # 补召回
            extra_results = self._rag.search(supplemental_query, top_k=8, decompose=True)
            extra_docs: list[str] = extra_results.get("documents", [[]])[0]
            if extra_docs:
                extra_parts = [f"【补充参考知识{i}】{doc}" for i, doc in enumerate(extra_docs, 1)]
                if documents:
                    context_str = context_str + "\n" + "\n".join(extra_parts)
                else:
                    context_str = "\n".join(extra_parts)
            self._last_search_results = extra_results

            # 重新生成
            messages = self._build_messages(requirement_text, context_str)
            reply = chat(messages, temperature=GENERATOR_TEMPERATURE)
            cases = self._parse_with_retry(reply, messages)

        return cases

    def generate_stream(
        self,
        requirement_text: str,
        use_knowledge: bool = True,
        use_history: bool = True,
        sim_threshold: float | None = None,
    ) -> Generator[dict[str, Any], None, None]:
        """流式生成测试用例，逐阶段 yield 进度信息供 UI 实时展示。

        内部流程与 generate() 完全一致：
        ① RAG 检索 → ② 拼接上下文 → ③ 构建 messages
        → ④ 流式调用 LLM（逐块拼接）→ ⑤ 解析 JSON → ⑥ yield 结果

        简化方案：先流式拼接完整返回文本，再统一 JSON 解析。
        不做增量逐块解析，避免大模型输出残缺/转义/换行导致解析崩溃。

        解析失败时 fallback 调用非流式 chat() 重试一次。

        Args:
            requirement_text: 用户输入的需求描述文本
            use_knowledge: 是否检索企业规范库
            use_history: 是否检索历史用例库
            sim_threshold: 相似度阈值（None→使用RAG默认值）

        Yields:
            阶段性字典，调用方根据 stage 字段判断：
            - {"stage": "rag_done", "doc_count": N}
            - {"stage": "generating"}
            - {"stage": "generating_progress", "chars": N, "chunks": N}
            - {"stage": "done", "cases": [...], "total": N}
        """
        # ① RAG 检索最相关的知识片段（与 generate() 相同逻辑）
        results: dict[str, Any] = self._rag.search(
            requirement_text,
            top_k=RAG_TOP_K,
            use_knowledge=use_knowledge,
            use_history=use_history,
            sim_threshold=sim_threshold,
            decompose=True,
        )
        self._last_search_results = results
        documents: list[str] = results.get("documents", [[]])[0]

        # 通知 UI：检索阶段完成
        yield {"stage": "rag_done", "doc_count": len(documents)}

        # ② 拼接参考上下文字符串
        if documents:
            context_parts: list[str] = [
                f"【参考知识{i}】{doc}" for i, doc in enumerate(documents, 1)
            ]
            context_str: str = "\n".join(context_parts)
        else:
            context_str = "（无相关参考知识）"

        # ③ 构建 messages
        messages: list[dict[str, str]] = self._build_messages(
            requirement_text, context_str
        )

        # 通知 UI：开始调用 AI 模型
        yield {"stage": "generating"}

        # ④ 流式调用 LLM，逐块拼接完整返回文本
        full_reply: str = ""
        chunk_count: int = 0
        try:
            for chunk_text in stream_chat(
                messages, temperature=GENERATOR_TEMPERATURE
            ):
                full_reply += chunk_text
                chunk_count += 1
                # 每隔约 10 块通知一次进度，避免过于频繁刷新 UI
                if chunk_count % 10 == 0:
                    yield {
                        "stage": "generating_progress",
                        "chars": len(full_reply),
                        "chunks": chunk_count,
                    }
        except RuntimeError as stream_exc:
            # 流式中断：友好提示，不直接崩程序
            logger.exception("流式生成中断")
            raise RuntimeError(
                f"AI 模型流式生成过程中连接中断，请重试。原因: {stream_exc}"
            ) from stream_exc

        # ⑤ + ⑥ 解析 JSON（复用 _parse_with_retry 保证解析逻辑统一）
        #         流式优先尝试直接解析，失败则 fallback 非流式重试
        try:
            cases: list[dict[str, Any]] = self._extract_json(full_reply)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning(
                "流式 JSON 解析失败: %s，fallback 非流式重试", exc
            )
            reply: str = chat(messages, temperature=GENERATOR_TEMPERATURE)
            cases = self._extract_json(reply)

        # 核查-补召回-重生成闭环
        fact_result = self.verify_against_context(cases)
        failed_cases = [r for r in fact_result.get("results", []) if r.get("verdict") == "fail"]
        if not fact_result.get("overall_pass", True) or failed_cases:
            yield {"stage": "fact_check_retry"}
            # 构造补召回查询
            parts: list[str] = []
            for fc in failed_cases:
                ci = fc.get("case_index", -1)
                er = cases[ci].get("expected_result", "") if 0 <= ci < len(cases) else ""
                parts.append(f"{fc.get('title', '')} {er[:100]}")
            supplemental_query = "以下场景需要补充知识：" + " | ".join(parts)

            # 补召回
            extra_results = self._rag.search(supplemental_query, top_k=8, decompose=True)
            extra_docs: list[str] = extra_results.get("documents", [[]])[0]
            if extra_docs:
                extra_parts = [f"【补充参考知识{i}】{doc}" for i, doc in enumerate(extra_docs, 1)]
                if documents:
                    context_str = context_str + "\n" + "\n".join(extra_parts)
                else:
                    context_str = "\n".join(extra_parts)
            self._last_search_results = extra_results

            # 重新生成（流式）
            messages = self._build_messages(requirement_text, context_str)
            full_reply = ""
            chunk_count = 0
            try:
                for chunk_text in stream_chat(messages, temperature=GENERATOR_TEMPERATURE):
                    full_reply += chunk_text
                    chunk_count += 1
                    if chunk_count % 10 == 0:
                        yield {"stage": "generating_progress", "chars": len(full_reply), "chunks": chunk_count}
            except RuntimeError as stream_exc:
                logger.exception("流式生成中断(重试)")
                raise RuntimeError(f"AI 模型流式生成过程中连接中断，请重试。原因: {stream_exc}") from stream_exc
            try:
                cases = self._extract_json(full_reply)
            except (json.JSONDecodeError, ValueError):
                reply = chat(messages, temperature=GENERATOR_TEMPERATURE)
                cases = self._extract_json(reply)

        # 通知 UI：生成完成，返回最终用例列表
        yield {"stage": "done", "cases": cases, "total": len(cases)}

    @property
    def last_search_results(self) -> dict[str, Any] | None:
        """最近一次 generate() 的 RAG 检索原始结果，供 UI 溯源展示。

        Returns:
            ChromaDB query 格式的 dict，包含 ids/documents/metadatas/distances
        """
        return self._last_search_results

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _build_messages(
        self, requirement: str, context: str
    ) -> list[dict[str, str]]:
        """构建发送给 LLM 的 messages（从 PromptManager 获取模板并填充）。

        Args:
            requirement: 需求文本
            context: 拼接好的参考上下文

        Returns:
            [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}]
        """
        # 若知识库无相关内容，显式注入警告标记提醒 LLM
        if "无相关参考知识" in context or "（无相关参考知识）" in context:
            context = (
                "⚠️ 知识库中未找到与该需求直接相关的技术规范或历史用例。"
                "请严格仅基于通用测试方法（等价类划分、边界值分析、场景法）生成用例，"
                "总数不超过3条，不要编造任何具体规则、数值或业务逻辑。"
            )
        return PromptManager.get_messages(
            "generator", requirement=requirement, context=context
        )

    def _parse_with_retry(
        self, reply: str, messages: list[dict[str, str]]
    ) -> list[dict[str, Any]]:
        """尝试解析 JSON，失败则重试一次 LLM 调用。

        Args:
            reply: LLM 原始回复文本
            messages: 原始 messages（重试时复用）

        Returns:
            解析后的用例列表

        Raises:
            RuntimeError: 两次尝试均失败
        """
        try:
            return self._extract_json(reply)
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning("首次 JSON 解析失败: %s，正在重试...", exc)
            reply = chat(messages, temperature=GENERATOR_TEMPERATURE)
            try:
                return self._extract_json(reply)
            except (json.JSONDecodeError, ValueError) as exc2:
                raise RuntimeError(
                    f"JSON 解析重试仍然失败。错误: {exc2}\n"
                    f"原始 LLM 回复:\n{reply}"
                ) from exc2

    def _extract_json(self, text: str) -> list[dict[str, Any]]:
        """从 LLM 回复中提取 JSON 数组并解析为 Python 列表。

        处理 ```json ... ``` 或 ``` ... ``` 包裹的代码块。

        Args:
            text: LLM 原始回复文本

        Returns:
            解析后的 Python 列表

        Raises:
            json.JSONDecodeError: JSON 解析失败
        """
        text = text.strip()
        # 匹配代码块标记并提取其中的 JSON
        match: re.Match[str] | None = re.search(
            r"```(?:json)?\s*([\s\S]*?)```", text
        )
        if match:
            text = match.group(1).strip()
        return json.loads(text)


    # ------------------------------------------------------------------
    # 事实核查
    # ------------------------------------------------------------------

    def verify_against_context(self, cases: list[dict[str, Any]]) -> dict[str, Any]:
        """事实核查：验证生成用例是否可追溯到 RAG 召回片段。

        Args:
            cases: 待核查的用例列表

        Returns:
            {"overall_pass": bool, "total": int, "passed": int, "failed": int,
             "results": [{"case_index": int, "title": str, "verdict": str, "evidence": str}]}

        调用 LLM 失败时返回兜底报告，不抛异常。
        """
        search_meta = self._last_search_results
        if not search_meta:
            return {"overall_pass": True, "total": len(cases), "passed": len(cases),
                    "failed": 0, "results": [], "note": "无知识库上下文，跳过核查"}

        docs = search_meta.get("documents", [[]])[0]
        if not docs:
            return {"overall_pass": True, "total": len(cases), "passed": len(cases),
                    "failed": 0, "results": [], "note": "知识库为空，跳过核查"}

        # 拼接 RAG 上下文（截断防止超 token）
        rag_context = "\n\n---\n\n".join(doc[:1200] for doc in docs[:15])
        if len(rag_context) > 12000:
            rag_context = rag_context[:12000] + "\n…(truncated)"

        import json as _json
        cases_json = _json.dumps(cases, ensure_ascii=False, indent=2)
        if len(cases_json) > 15000:
            cases_json = cases_json[:15000] + "\n…(truncated)"

        messages = PromptManager.get_fact_check_messages(rag_context, cases_json)

        try:
            reply = chat(messages, temperature=0.0)
            result = self._extract_json_obj(reply)
            return result
        except Exception as exc:
            logger.warning("Fact check failed: %s", exc)
            return {"overall_pass": True, "total": len(cases), "passed": len(cases),
                    "failed": 0, "results": [], "note": f"核查模块异常: {exc}"}

    def _extract_json_obj(self, text: str) -> dict[str, Any]:
        """从 LLM 回复中提取 JSON 对象并解析。"""
        import re as _re
        text = text.strip()
        m = _re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        if m:
            text = m.group(1).strip()
        import json as _json
        return _json.loads(text)


# ---------------------------------------------------------------------------
# 自测
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import tempfile

    print("=" * 50)
    print("TestCaseGenerator 自测")
    print("=" * 50)

    # 临时目录 ChromaDB（ignore_cleanup_errors 处理 Windows 文件锁定）
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        rag: BasicRAG = BasicRAG(persist_dir=tmpdir)
        rag.add_documents([
            "密码长度应至少8位，不超过128位，需包含大小写字母和数字的组合。",
            "手机号格式需正则校验，中国大陆手机号为11位数字，以1开头。",
            "测试用例应覆盖正常与异常流程，包括边界值测试和等价类划分。",
        ])
        print(f"已添加 {rag.count} 条文档到向量库")

        generator: TestCaseGenerator = TestCaseGenerator(rag)
        cases: list[dict[str, Any]] = generator.generate(
            "用户登录功能需支持手机号和密码登录，密码6-20位"
        )

        print(f"\n生成用例数量: {len(cases)}")
        if cases:
            first: dict[str, Any] = cases[0]
            print(f"第一条用例标题: {first['title']}")
            print(f"  优先级: {first['priority']}")
            print(f"  步骤数: {len(first.get('steps', []))}")
        print("\n自测完成！")
