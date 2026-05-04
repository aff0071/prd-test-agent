"""
PRD Test Agent — 双栏人机共创主控模块。
左栏：需求输入 + 配置 + 聊天微调 + 思维链
右栏：用例表格 + 导出 + 评审 + 归档

由 streamlit_app.py 调用 main()，本模块负责全部流程编排。
"""

import json
import logging
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import streamlit as st

# 项目根目录加入 sys.path（确保各模块可独立运行）
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from core.parser import DocumentParser
from core.rag_basic import BasicRAG
from core.two_layer_rag import TwoLayerRAG
from core.generator import TestCaseGenerator
from core.critic_agent import CriticAgent

from ui.components import (
    render_chat_history,
    render_critic_report,
    render_empty_state,
    render_export_buttons,
    render_source_panel,
    render_test_case_table,
    render_think_chain,
)
from ui.sidebar import render_env_config, render_sidebar
from ui.knowledge_base import render_kb_stats, render_doc_list, render_kb_upload

logger = logging.getLogger(__name__)


# ======================================================================
# 工具函数
# ======================================================================

def _init_rag(mode: str) -> BasicRAG:
    """创建或获取 RAG 实例（按模式缓存到 session_state）。

    Args:
        mode: "Basic" 或 "TwoLayer"

    Returns:
        BasicRAG 或其子类 TwoLayerRAG 实例
    """
    key: str = f"rag_{mode}"
    if key not in st.session_state:
        persist_dir: str = os.path.join(tempfile.gettempdir(), "prd_test_agent_chroma")
        if mode == "TwoLayer":
            rag: BasicRAG = TwoLayerRAG(persist_dir=persist_dir)
        else:
            rag = BasicRAG(persist_dir=persist_dir)
        st.session_state[key] = rag
    return st.session_state[key]


def _parse_uploaded_file(uploaded_file: Any) -> str | None:
    """解析上传的 PDF/DOCX 文件，返回文本内容。

    Args:
        uploaded_file: Streamlit UploadedFile 对象

    Returns:
        提取的纯文本，解析失败返回 None

    Raises:
        RuntimeError: 文件解析失败时抛出
    """
    parser: DocumentParser = DocumentParser()
    suffix: str = os.path.splitext(uploaded_file.name)[1]
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(uploaded_file.read())
        tmp_path: str = tmp.name
    try:
        text: str | None = parser.parse(tmp_path)
        return text.strip() if text else None
    except Exception as exc:
        raise RuntimeError(f"文件解析失败（{uploaded_file.name}）: {exc}") from exc
    finally:
        os.unlink(tmp_path)


def _is_refine_instruction(user_input: str) -> bool:
    """检测用户输入是否包含微调关键词。

    Args:
        user_input: 用户在聊天框输入的文本

    Returns:
        True 表示需要触发重新生成流程
    """
    KEYWORDS: list[str] = ["增加", "删除", "修改", "合并", "优先级"]
    return any(kw in user_input for kw in KEYWORDS)


def _normalize_steps(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """去除测试步骤中的嵌套序号前缀，还原为纯文本步骤。

    处理 LLM 可能生成的 \"1.1 xxx\"、\"2.2 xxx\" 等重复嵌套序号，
    将其清洗为无前缀的纯文本步骤。步骤编号由渲染层统一添加。

    Args:
        cases: 用例字典列表

    Returns:
        清洗后的用例列表（修改发生在原列表上）
    """
    for case in cases:
        steps: list[str] = case.get("steps", [])
        cleaned: list[str] = []
        for s in steps:
            # 去除多级嵌套序号（如 "1.1 "、"2.2.1 "、"3.3.1) "）
            s = re.sub(r'^\s*\d+(?:\.\d+)+[.)]\s*', '', s)
            # 去除单级序号（如 "1. "、"2) "，要求分隔符后有空格，避免误伤 "2.5小时" 等内容）
            s = re.sub(r'^\s*\d+[.)]\s+', '', s)
            cleaned.append(s)
        case["steps"] = cleaned
    return cases


def _run_generation(
    requirement_text: str,
    rag_mode: str,
    use_knowledge: bool = True,
    use_history: bool = True,
) -> int:
    """执行生成流水线：RAG 检索 → LLM 生成 → 存入 session_state。

    Args:
        requirement_text: 需求文本（可能包含微调指令拼接）
        rag_mode: RAG 模式 "Basic" 或 "TwoLayer"
        use_knowledge: 是否检索企业规范库
        use_history: 是否检索历史用例库

    Returns:
        生成的用例数量
    """
    rag: BasicRAG = _init_rag(rag_mode)
    generator: TestCaseGenerator = TestCaseGenerator(rag)
    cases: list[dict[str, Any]] = generator.generate(
        requirement_text,
        use_knowledge=use_knowledge,
        use_history=use_history,
    )

    st.session_state.test_cases = _normalize_steps(cases)
    st.session_state.report = None
    st.session_state.generation_done = True
    st.session_state.search_meta = generator.last_search_results

    return len(cases)


# ======================================================================
# 主应用入口
# ======================================================================

def main() -> None:
    """Streamlit 双栏人机共创主流程。

    左栏（40%）：需求输入 → 文件上传 → RAG 模式 → 生成按钮
               → 环境配置 → 知识溯源 → 思维链 → 聊天微调
    右栏（60%）：用例表格 → 导出按钮 → AI 评审 → 归档入库
    """
    # ---- 标题 ----
    st.markdown(
        '<p class="main-title">PRD Test Agent</p>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<p class="subtitle">'
        '输入需求 → RAG 检索 → LLM 生成 → 评审 → 微调 → 导出 | 双栏人机共创模式'
        '</p>',
        unsafe_allow_html=True,
    )
    st.divider()

    # ---- 侧边栏配置中心 ----
    api_key, use_knowledge, use_history = render_sidebar()

    # ---- 初始化 session_state ----
    defaults: dict[str, Any] = {
        "test_cases": [],
        "report": None,
        "file_texts": [],
        "requirement_text": "",
        "rag_mode": "Basic",
        "search_meta": None,
        "chat_history": [],
        "think_chain": "",
        "generation_done": False,
        "golden_case_input": "",
        "use_knowledge": use_knowledge,
        "use_history": use_history,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    # ---- 全局状态栏（仅在有用例时显示） ----
    if st.session_state.test_cases:
        col_status1, col_status2, col_status3 = st.columns(3)
        with col_status1:
            st.markdown(
                f'<div class="stat-badge">'
                f'<span class="stat-number">{len(st.session_state.test_cases)}</span>'
                f'<span class="stat-label">当前用例</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
        with col_status2:
            rag_mode_label = st.session_state.rag_mode
            st.markdown(
                f'<div class="stat-badge">'
                f'<span class="stat-number">{rag_mode_label}</span>'
                f'<span class="stat-label">RAG模式</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
        with col_status3:
            kb_rag = _init_rag("Basic")
            total_kb = kb_rag.count if hasattr(kb_rag, 'count') else "?"
            st.markdown(
                f'<div class="stat-badge">'
                f'<span class="stat-number">{total_kb}</span>'
                f'<span class="stat-label">知识库片段</span>'
                f'</div>',
                unsafe_allow_html=True,
            )
        st.divider()

    # ---- 双Tab布局 ----
    tab1, tab2 = st.tabs(["💬 智能共创工作台", "📚 知识库管理"])

    # ================================================================
    # Tab1：智能共创工作台 — 双栏布局
    # ================================================================
    with tab1:
        # ---- 双栏布局：左 40% / 右 60% ----
        left, right = st.columns([4, 6], gap="large")

        # ========================
        # 左栏：输入 + 配置 + 聊天 + 思维链
        # ========================
        with left:
            st.markdown("### 输入需求")

            # --- 需求文本 ---
            requirement: str = st.text_area(
                "需求描述",
                value=st.session_state.requirement_text,
                height=100,
                placeholder="例如：用户登录功能需支持手机号和密码登录，密码6-20位，连续5次失败锁定15分钟",
                help="粘贴你的需求文本，越详细越好。",
                key="requirement_input",
            )
            st.session_state.requirement_text = requirement

            # --- API Key 状态提示 ---
            if not api_key:
                st.warning("⚠️ 未配置 API Key，请在左侧边栏输入或配置 .env 文件后刷新页面")
            elif not st.session_state.requirement_text.strip():
                st.caption("✅ DeepSeek V4 Pro 已就绪，请输入需求描述后开始生成")

            # ---- 生成状态提示区（位于需求输入与生成按钮之间） ----
            if st.session_state.get("gen_pending", False):
                st.session_state.gen_pending = False
                if not st.session_state.requirement_text.strip():
                    st.error("请先输入需求描述。")
                else:
                    try:
                        rag_gen: BasicRAG = _init_rag(st.session_state.rag_mode)
                        generator: TestCaseGenerator = TestCaseGenerator(rag_gen)
                        with st.status("🚀 正在工作...", expanded=True) as status:
                            progress_placeholder = st.empty()
                            final_cases: list[dict[str, Any]] = []
                            final_total: int = 0
                            doc_count: int = 0
                            for update in generator.generate_stream(
                                st.session_state.requirement_text,
                                use_knowledge=st.session_state.use_knowledge,
                                use_history=st.session_state.use_history,
                            ):
                                stage: str = update.get("stage", "")
                                if stage == "rag_done":
                                    doc_count = update.get("doc_count", 0)
                                    si_status = generator.last_search_results.get("search_info", {}) if generator.last_search_results else {}
                                    sub_label = f"（已拆分为 {len(si_status.get('sub_queries', []))} 个子问题检索）" if si_status.get("sub_queries") else ""
                                    status.update(
                                        label=f"📚 已从知识库检索 {doc_count} 条相关知识片段{sub_label}",
                                        state="running",
                                    )
                                elif stage == "generating":
                                    status.update(
                                        label="🤖 DeepSeek V4 正在逐条编写测试用例…",
                                        state="running",
                                    )
                                elif stage == "generating_progress":
                                    chars: int = update.get("chars", 0)
                                    progress_placeholder.write(
                                        f"✍️ 已生成 {chars} 字符，模型持续输出中…"
                                    )
                                elif stage == "done":
                                    final_cases = update.get("cases", [])
                                    final_total = update.get("total", 0)
                                    status.update(
                                        label=f"✅ 完成！共生成 {final_total} 条高质量测试用例",
                                        state="complete",
                                    )
                                    lines = []
                                    for i, c in enumerate(final_cases[:10]):
                                        lines.append(f"{i + 1}. {c.get('title', '?')}")
                                    if len(final_cases) > 10:
                                        lines.append(
                                            f"… 及其他 {len(final_cases) - 10} 条"
                                        )
                                    progress_placeholder.markdown("\n".join(lines))
                            st.session_state.test_cases = _normalize_steps(final_cases)
                            st.session_state.report = None
                            st.session_state.generation_done = True
                            st.session_state.search_meta = generator.last_search_results
                            # 事实核查
                            try:
                                fact_result = generator.verify_against_context(st.session_state.test_cases)
                                st.session_state.fact_check = fact_result
                            except Exception:
                                st.session_state.fact_check = None
                            # 追加拆分信息
                            search_info_main = generator.last_search_results.get("search_info", {}) if generator.last_search_results else {}
                            sub_qs_main = search_info_main.get("sub_queries", [])
                            decompose_note = ""
                            if sub_qs_main:
                                decompose_note = f"\n🧩 复杂需求已拆分为 {len(sub_qs_main)} 个子问题分别检索合并"
                            st.session_state.think_chain = (
                                f"需求分析完成，RAG 检索 {doc_count} 条知识片段，"
                                f"LLM 流式生成 {final_total} 条测试用例。"
                                f"{decompose_note}"
                            )
                        st.toast(f"已生成 {final_total} 条用例", icon="✅")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"生成失败: {exc}")
                        logger.exception("Generation failed")

            if st.session_state.get("refine_pending", False):
                st.session_state.refine_pending = False
                user_msg_refine: str = st.session_state.get("refine_user_msg", "")
                refined_req: str = (
                    f"需求：{st.session_state.requirement_text}\n"
                    f"用户补充要求：{user_msg_refine}"
                )
                try:
                    rag_refine: BasicRAG = _init_rag(st.session_state.rag_mode)
                    gen_refine: TestCaseGenerator = TestCaseGenerator(rag_refine)
                    with st.status("🚀 正在工作...", expanded=True) as status_refine:
                        placeholder_refine = st.empty()
                        total_cases: int = 0
                        for update in gen_refine.generate_stream(
                            refined_req,
                            use_knowledge=st.session_state.use_knowledge,
                            use_history=st.session_state.use_history,
                        ):
                            stage: str = update.get("stage", "")
                            if stage == "rag_done":
                                si_refine_status = gen_refine.last_search_results.get("search_info", {}) if gen_refine.last_search_results else {}
                                sub_label_refine = f"（已拆分为 {len(si_refine_status.get('sub_queries', []))} 个子问题检索）" if si_refine_status.get("sub_queries") else ""
                                status_refine.update(
                                    label=f"📚 已从知识库检索 {update['doc_count']} 条相关知识片段{sub_label_refine}",
                                    state="running",
                                )
                            elif stage == "generating":
                                status_refine.update(
                                    label="🤖 DeepSeek V4 正在逐条编写测试用例…",
                                    state="running",
                                )
                            elif stage == "generating_progress":
                                placeholder_refine.write(
                                    f"✍️ 已生成 {update['chars']} 字符，模型持续输出中…"
                                )
                            elif stage == "done":
                                cases_refine: list[dict[str, Any]] = update["cases"]
                                total_cases = update["total"]
                                st.session_state.test_cases = _normalize_steps(cases_refine)
                                st.session_state.report = None
                                st.session_state.generation_done = True
                                st.session_state.search_meta = (
                                    gen_refine.last_search_results
                                )
                                # 事实核查
                                try:
                                    fact_result_refine = gen_refine.verify_against_context(st.session_state.test_cases)
                                    st.session_state.fact_check = fact_result_refine
                                except Exception:
                                    st.session_state.fact_check = None
                                status_refine.update(
                                    label=f"✅ 完成！共生成 {total_cases} 条高质量测试用例",
                                    state="complete",
                                )
                                lines = []
                                for i, c in enumerate(cases_refine[:10]):
                                    lines.append(f"{i + 1}. {c.get('title', '?')}")
                                if len(cases_refine) > 10:
                                    lines.append(
                                        f"… 及其他 {len(cases_refine) - 10} 条"
                                    )
                                placeholder_refine.markdown("\n".join(lines))
                        # 追加拆分信息
                        si_refine = gen_refine.last_search_results.get("search_info", {}) if gen_refine.last_search_results else {}
                        sub_qs_refine = si_refine.get("sub_queries", [])
                        decompose_note_refine = ""
                        if sub_qs_refine:
                            decompose_note_refine = f"\n🧩 复杂需求已拆分为 {len(sub_qs_refine)} 个子问题分别检索合并"
                        st.session_state.think_chain = (
                            f"🔄 微调重新生成完成，共 {total_cases} 条用例。"
                            f"\n原需求：{st.session_state.requirement_text[:60]}…"
                            f"\n指令：{user_msg_refine}"
                            f"{decompose_note_refine}"
                        )
                        st.session_state.chat_history.append({
                            "role": "assistant",
                            "content": (
                                f"已根据「{user_msg_refine}」重新生成"
                                f" {total_cases} 条用例，请查看右侧表格。"
                            ),
                        })
                        st.toast(f"已重新生成 {total_cases} 条用例", icon="✅")
                        st.rerun()
                except Exception as exc:
                    st.error(f"微调生成失败: {exc}")
                    logger.exception("Refine generation failed")

            # --- 文件上传（含 RAG 配置与生成按钮）---
            has_history: bool = bool(st.session_state.chat_history)
            uploaded_count: int = len(st.session_state.get("file_uploader") or [])
            expander_label: str = (
                "📂 上传/补充需求文档"
                + (f"（{uploaded_count} 个文件）" if uploaded_count > 0 else "")
            )
            with st.expander(expander_label, expanded=not has_history):
                uploaded_files = st.file_uploader(
                    "支持 PDF / DOCX",
                    type=["pdf", "docx"],
                    accept_multiple_files=True,
                    help="上传相关需求文档作为 RAG 知识库。",
                    key="file_uploader",
                )

                # --- RAG 模式 ---
                rag_mode: str = st.selectbox(
                    "RAG 检索模式",
                    ["Basic", "TwoLayer"],
                    index=0 if st.session_state.rag_mode == "Basic" else 1,
                    help="Basic: 纯向量检索 | TwoLayer: 向量粗筛 + LLM 精排（更准但更慢）",
                    key="rag_selector",
                )
                st.session_state.rag_mode = rag_mode

                # --- RAG 源独立开关 ---
                col_kb, col_hist = st.columns(2)
                with col_kb:
                    use_knowledge = st.checkbox(
                        "📚 参考技术规范",
                        value=st.session_state.use_knowledge,
                        help="检索企业规范库 company_knowledge",
                        key="use_knowledge_cb",
                    )
                    st.session_state.use_knowledge = use_knowledge
                with col_hist:
                    use_history = st.checkbox(
                        "🕰️ 参考历史案例",
                        value=st.session_state.use_history,
                        help="检索历史用例库 history_cases",
                        key="use_history_cb",
                    )
                    st.session_state.use_history = use_history

                # --- 生成按钮 ---
                gen_clicked: bool = st.button(
                    "生成测试用例",
                    type="primary",
                    use_container_width=True,
                    key="generate_btn",
                )
                if gen_clicked:
                    if not st.session_state.requirement_text.strip():
                        st.error("请先输入需求描述。")
                    else:
                        if uploaded_files:
                            try:
                                rag_pre: BasicRAG = _init_rag(st.session_state.rag_mode)
                                for uf in uploaded_files:
                                    text: str | None = _parse_uploaded_file(uf)
                                    if text:
                                        rag_pre.add_documents(
                                            [text], metadatas=[{"source": uf.name}]
                                        )
                                        st.toast(f"已加载文档: {uf.name}")
                            except Exception as exc:
                                st.error(f"文件处理失败: {exc}")
                                logger.exception("File processing failed")
                        st.session_state.gen_pending = True
                        st.rerun()

            # --- 环境配置 ---
            render_env_config()

            # --- 知识库片段溯源（始终可见）---
            with st.expander(
                "📚 本次生成参考的知识库片段",
                expanded=st.session_state.search_meta is not None,
            ):
                search_meta = st.session_state.search_meta
                if search_meta:
                    # 展示问题拆分信息
                    search_info = search_meta.get("search_info", {})
                    sub_queries = search_info.get("sub_queries", [])
                    if sub_queries:
                        st.caption(f"🧩 复杂需求已自动拆分为 {len(sub_queries)} 个子问题分别检索：")
                        for si, sq in enumerate(sub_queries, 1):
                            st.caption(f"  {si}. {sq[:80]}{'…' if len(sq) > 80 else ''}")
                        st.markdown("---")
                    docs = search_meta.get("documents", [[]])[0]
                    metas = search_meta.get("metadatas", [[]])[0]
                    distances = search_meta.get("distances", [[]])[0]
                    if docs:
                        sources: list[str] = []
                        seen: set[str] = set()
                        for i in range(len(docs)):
                            src = metas[i].get("source", "未知") if i < len(metas) else "未知"
                            if src not in seen:
                                sources.append(src)
                                seen.add(src)
                        st.markdown(f"**📄 引用来源:** {' & '.join(sources)}")
                        st.caption(f"共检索到 {len(docs)} 条相关片段：")
                        for i, doc in enumerate(docs):
                            source = metas[i].get("source", "未知") if i < len(metas) else "未知"
                            chunk_idx = metas[i].get("chunk_index", "?") if i < len(metas) else "?"
                            coll = metas[i].get("collection", "") if i < len(metas) else ""
                            dist = distances[i] if i < len(distances) else None
                            label_parts = [f"`{source}` 片段#{chunk_idx}"]
                            if coll:
                                label_parts.append(f"库:{coll}")
                            if dist is not None:
                                label_parts.append(f"距离 {dist:.4f}")
                            frag_label = f"**#{i + 1}** " + " · ".join(label_parts)
                            preview = doc[:200].replace("\n", " ")
                            if len(doc) > 200:
                                preview += "…"
                            st.info(f"{frag_label}\n\n{preview}")
                    else:
                        st.caption("（本次生成未使用知识库片段）")
                else:
                    st.info("💡 生成测试用例后，将在此展示 RAG 检索到的知识库参考片段、来源文件和相似度距离")

            # --- 思维链展示（始终可见）---
            with st.expander(
                "🧠 AI 分析过程",
                expanded=bool(st.session_state.think_chain),
            ):
                if st.session_state.think_chain:
                    st.info(st.session_state.think_chain)
                else:
                    st.caption("💡 生成测试用例后，将在此展示 AI 的需求分析、RAG检索和推理过程")

            # --- 会话式聊天框 ---
            st.markdown("---")
            st.markdown("##### 💬 微调指令")
            st.caption("输入「增加/删除/修改/合并/优先级」等指令来微调用例")

            # 聊天历史（自适应高度，有历史时限制高度避免撑开页面）
            chat_history = st.session_state.chat_history
            chat_height = min(400, max(120, len(chat_history) * 72)) if chat_history else 60
            chat_container = st.container(height=chat_height, border=False)
            with chat_container:
                render_chat_history(chat_history)

            # 聊天输入
            chat_input: str | None = st.chat_input("输入微调指令或补充要求…", key="chat_input")
            if chat_input:
                user_msg: str = chat_input.strip()
                st.session_state.chat_history.append({"role": "user", "content": user_msg})

                if _is_refine_instruction(user_msg):
                    st.session_state.think_chain = "根据您的微调指令重新生成中…"
                    st.session_state.refine_pending = True
                    st.session_state.refine_user_msg = user_msg
                    st.rerun()
                else:
                    # 非微调指令：提示用户使用关键词
                    st.session_state.chat_history.append({
                        "role": "assistant",
                        "content": (
                            "收到您的消息。如需微调用例，请使用包含"
                            "「增加/删除/修改/合并/优先级」等关键词的指令。"
                        ),
                    })
                    st.rerun()

        # ========================
        # 右栏：结果展示 + 操作（3 子 Tab）
        # ========================
        with right:
            cases: list[dict[str, Any]] = st.session_state.test_cases

            # --- 模块级统计展示 ---
            if cases:
                stats_text: str = f"📊 当前共 **{len(cases)}** 条用例"
                modules: set[str] = set()
                for c in cases:
                    if "module" in c and c["module"]:
                        modules.add(str(c["module"]))
                if modules:
                    stats_text += f" | 覆盖模块: {', '.join(sorted(modules))}"
                st.markdown(stats_text)

            # 事实核查状态
            fact = st.session_state.get("fact_check")
            if fact and fact.get("total", 0) > 0:
                passed = fact.get("passed", 0)
                failed = fact.get("failed", 0)
                if failed == 0 and fact.get("overall_pass", True):
                    st.success(f"✅ 事实核查通过 — {passed}/{fact['total']} 条用例可追溯到知识库")
                elif failed > 0:
                    st.warning(f"⚠️ 事实核查 — {passed} 通过 / {failed} 无法验证 / 共 {fact['total']} 条")
                note = fact.get("note", "")
                if note:
                    st.caption(note)

            if cases:
                tabs = st.tabs(["📊 表格视图", "🔍 源码/编辑", "⚖️ 智能评估"])

                # ============================================================
                # Tab 1：表格视图
                # ============================================================
                with tabs[0]:
                    edited: list[dict[str, Any]] | None = render_test_case_table(
                        cases, key="main_editor"
                    )
                    if edited is not None:
                        st.session_state.test_cases = edited

                    st.caption("")
                    render_export_buttons(st.session_state.test_cases)

                    # --- 归档按钮 ---
                    st.caption("")
                    st.markdown("### 知识库回流")
                    archive_clicked: bool = st.button(
                        "确认最终版并归档入库",
                        type="primary",
                        use_container_width=True,
                        help="将当前编辑后的用例作为高质量样本存入知识库。",
                        key="archive_btn",
                    )
                    if archive_clicked:
                        if not st.session_state.requirement_text.strip():
                            st.warning("请先在左侧输入需求描述。")
                        else:
                            with st.spinner("正在归档用例到知识库..."):
                                try:
                                    rag: BasicRAG = _init_rag(st.session_state.rag_mode)
                                    archive_cases: list[dict[str, Any]] = st.session_state.test_cases
                                    texts: list[str] = []
                                    metadatas: list[dict[str, Any]] = []
                                    for case in archive_cases:
                                        parts: list[str] = [
                                            f"模块：{st.session_state.requirement_text.strip()[:80]}",
                                            f"用例标题：{case.get('title', '无标题')}",
                                            f"优先级：{case.get('priority', 'P1')}",
                                            f"步骤：{' → '.join(case.get('steps', []))}",
                                            f"预期结果：{case.get('expected_result', '无')}",
                                        ]
                                        texts.append("\n".join(parts))
                                        metadatas.append({
                                            "confirmed": True,
                                            "source": f"人工确认-{st.session_state.requirement_text.strip()[:20]}",
                                            "priority": case.get("priority", "P1"),
                                        })
                                    archived: int = rag.add_documents(
                                        texts, metadatas=metadatas, doc_type="case"
                                    )
                                    st.success(
                                        f"已归档 {len(archive_cases)} 条用例到知识库"
                                        f"（{archived} 个片段），未来生成将参考这些高质量样本。"
                                    )
                                    st.balloons()
                                    st.toast("🎉 用例已归档！下次生成将参考这些高质量样本", icon="🧠")
                                except Exception as exc:
                                    st.error(f"归档失败: {exc}")
                                    logger.exception("Archive failed")

                # ============================================================
                # Tab 2：源码/编辑
                # ============================================================
                with tabs[1]:
                    json_value: str = json.dumps(
                        st.session_state.test_cases,
                        indent=2,
                        ensure_ascii=False,
                    )
                    st.text_area(
                        "直接编辑 JSON",
                        value=json_value,
                        height=500,
                        key="json_editor",
                    )
                    if st.button(
                        "应用JSON修改",
                        type="primary",
                        use_container_width=True,
                        key="apply_json_btn",
                    ):
                        try:
                            new_cases: Any = json.loads(
                                st.session_state.json_editor
                            )
                            if not isinstance(new_cases, list):
                                st.error("JSON 必须是数组格式，当前为: " + type(new_cases).__name__)
                            else:
                                st.session_state.test_cases = new_cases
                                st.toast("✅ JSON已更新")
                                st.rerun()
                        except json.JSONDecodeError as exc:
                            st.error(f"JSON 解析失败: {exc}")
                    st.caption(
                        "💡 提示：直接编辑JSON可批量修改用例结构，修改后请切回「表格视图」查看"
                    )

                # ============================================================
                # Tab 3：智能评估
                # ============================================================
                with tabs[2]:
                    eval_container = st.container(height=550, border=False)
                    with eval_container:
                        golden_case: str = st.text_area(
                            "标准用例（可选）",
                            value=st.session_state.get("golden_case_input", ""),
                            height=68,
                            placeholder=(
                                "输入一条标准/黄金用例作为评审参考，"
                                "例如：输入合法手机号与合规密码，点击登录，预期跳转首页…"
                            ),
                            help="用于评审「标准用例参考度」维度。LLM 会参考此用例评估生成用例的覆盖偏差。",
                            key="golden_case_input",
                        )

                        review_clicked: bool = st.button(
                            "AI 评审",
                            type="secondary",
                            use_container_width=True,
                            key="review_btn",
                        )
                        if review_clicked:
                            with st.spinner("评审中..."):
                                try:
                                    critic: CriticAgent = CriticAgent()
                                    st.session_state.report = critic.review(
                                        st.session_state.test_cases,
                                        st.session_state.requirement_text,
                                        golden_case=golden_case,
                                    )
                                    # 未输入标准用例时，移除参考度评分维度
                                    if not golden_case.strip():
                                        if st.session_state.report:
                                            st.session_state.report.pop("reference_score", None)
                                            st.session_state.report["_hide_reference"] = True
                                except Exception as exc:
                                    st.error(f"评审失败: {exc}")

                        if st.session_state.report:
                            render_critic_report(st.session_state.report)
            elif st.session_state.generation_done:
                tabs_empty = st.tabs(["📊 表格视图", "🔍 源码/编辑", "⚖️ 智能评估"])
                with tabs_empty[0]:
                    st.info("生成完成但未获取到用例，请检查需求描述或重试")
                with tabs_empty[1]:
                    st.text_area(
                        "直接编辑 JSON",
                        value="[]",
                        height=500,
                        key="json_editor_empty",
                    )
                with tabs_empty[2]:
                    st.info("暂无用例可供评估")
            else:
                render_empty_state()

    # ================================================================
    # Tab2：知识库管理 — 统计概览 + 文档列表 + 上传
    # ================================================================
    with tab2:
        st.markdown("### 知识库管理")

        # 固定使用 BasicRAG 管理知识库
        kb_rag: BasicRAG = _init_rag("Basic")

        # ---- 上传区（置顶） ----
        render_kb_upload(kb_rag)

        # ---- 统计概览 ----
        try:
            kb_stats: dict[str, int] = kb_rag.get_stats()
            render_kb_stats(kb_stats)
        except Exception as exc:
            st.error(f"获取知识库统计失败: {exc}")
            kb_stats = {}

        st.divider()

        # ---- 双栏文档列表 ----
        col_left, col_right = st.columns(2)
        with col_left:
            render_doc_list("spec", "技术规范", "📚", kb_rag)
        with col_right:
            render_doc_list("case", "历史用例", "🕰️", kb_rag)
