"""
知识库管理页面组件 — 统计概览、文档列表、预览下载、文件上传。

由 ui/main.py 的 Tab2「📚 知识库管理」调用，
所有函数参数化，不直接依赖 st.session_state。
"""

import io
import os
from datetime import datetime
from typing import Any

import streamlit as st

from core.rag_basic import BasicRAG


# ======================================================================
# 统计卡片
# ======================================================================

def render_kb_stats(stats: dict[str, int]) -> None:
    """渲染知识库统计概览：4 个指标卡片一行排列。

    Args:
        stats: BasicRAG.get_stats() 返回的字典，
               含 company_knowledge_docs/chunks 和 history_cases_docs/chunks
    """
    st.markdown(
        '<p class="section-title">📊 知识库概览</p>',
        unsafe_allow_html=True,
    )
    col1, col2, col3, col4 = st.columns(4)

    spec_docs: int = stats.get("company_knowledge_docs", 0)
    spec_chunks: int = stats.get("company_knowledge_chunks", 0)
    case_docs: int = stats.get("history_cases_docs", 0)
    case_chunks: int = stats.get("history_cases_chunks", 0)

    with col1:
        st.markdown(
            f'<div class="stat-badge">'
            f'<span class="stat-number">{spec_docs}</span>'
            f'<span class="stat-label">份规范文档</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            f'<div class="stat-badge">'
            f'<span class="stat-number">{spec_chunks}</span>'
            f'<span class="stat-label">规范文档切片</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with col3:
        st.markdown(
            f'<div class="stat-badge">'
            f'<span class="stat-number">{case_docs}</span>'
            f'<span class="stat-label">份历史用例</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
    with col4:
        st.markdown(
            f'<div class="stat-badge">'
            f'<span class="stat-number">{case_chunks}</span>'
            f'<span class="stat-label">历史用例切片</span>'
            f'</div>',
            unsafe_allow_html=True,
        )


# ======================================================================
# 文档列表 + 预览 / 下载
# ======================================================================

def render_doc_list(
    doc_type: str,
    title: str,
    icon: str,
    rag_instance: BasicRAG,
) -> None:
    """渲染一个 collection 的文档列表，支持预览和下载。

    Args:
        doc_type: "spec" 或 "case"
        title: 列表标题（如 "技术规范"）
        icon: 标题图标 emoji（如 "📚"）
        rag_instance: BasicRAG 实例
    """
    st.subheader(f"{icon} {title}")

    try:
        docs: list[dict[str, Any]] = rag_instance.list_documents(doc_type)
    except Exception as exc:
        st.error(f"获取文档列表失败: {exc}")
        return

    if not docs:
        st.markdown(
            f'<div style="text-align:center;padding:24px;color:var(--text-muted);">'
            f'<span style="font-size:2rem;display:block;">📭</span>'
            f'暂无{title}文档<br>'
            f'<span style="font-size:0.8rem;">通过上方上传区添加</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
        return

    # 构建表格数据
    rows: list[dict[str, Any]] = []
    for d in docs:
        rows.append({
            "来源": d.get("source", "?"),
            "切片数": d.get("chunk_count", 0),
            "录入时间": d.get("date", "—"),
            "文档ID": d.get("doc_id", ""),
        })

    st.caption(f"共 {len(rows)} 份文档")
    st.dataframe(
        rows,
        column_config={
            "来源": st.column_config.TextColumn("文件名/来源", width="medium"),
            "切片数": st.column_config.NumberColumn("切片数", width="small"),
            "录入时间": st.column_config.TextColumn("录入时间", width="small"),
            "文档ID": st.column_config.TextColumn("文档ID", width="small"),
        },
        hide_index=True,
        use_container_width=True,
    )

    # 预览 / 下载操作
    st.markdown("---")
    selected_id: str = st.text_input(
        "输入文档ID进行操作",
        placeholder="例如: doc_0",
        key=f"kb_doc_id_{doc_type}",
    )
    btn_col1, btn_col2, btn_col3 = st.columns([1, 1, 1])
    with btn_col1:
        preview_clicked: bool = st.button(
            "👀 预览",
            type="secondary",
            use_container_width=True,
            key=f"kb_preview_{doc_type}",
        )
    with btn_col2:
        download_clicked: bool = st.button(
            "📥 下载",
            use_container_width=True,
            key=f"kb_download_{doc_type}",
        )
    with btn_col3:
        delete_clicked: bool = st.button(
            "🗑️ 删除",
            use_container_width=True,
            key=f"kb_delete_{doc_type}",
        )

    if preview_clicked:
        if not selected_id.strip():
            st.warning("请先输入文档ID")
        else:
            try:
                content: str = rag_instance.get_document_content(
                    selected_id.strip(), doc_type
                )
                st.markdown(f"**{title} — {selected_id.strip()}**")
                st.code(
                    content[:5000] + ("\n\n… (内容过长，已截断前 5000 字符)" if len(content) > 5000 else ""),
                    language="json" if doc_type == "case" else "text",
                )
            except Exception as exc:
                st.error(f"获取文档内容失败: {exc}")

    if download_clicked:
        if not selected_id.strip():
            st.warning("请先输入文档ID")
        else:
            try:
                content = rag_instance.get_document_content(
                    selected_id.strip(), doc_type
                )
                suffix: str = ".json" if doc_type == "case" else ".txt"
                fname: str = f"{selected_id.strip().replace(' ', '_')}{suffix}"
                st.download_button(
                    label=f"下载 {fname}",
                    data=content,
                    file_name=fname,
                    mime="application/json" if doc_type == "case" else "text/plain",
                    use_container_width=True,
                )
            except Exception as exc:
                st.error(f"获取文档内容失败: {exc}")

    # --- 删除逻辑（二次确认）---
    if delete_clicked:
        if not selected_id.strip():
            st.warning("请先输入要删除的文档ID")
        else:
            st.session_state[f"kb_confirm_delete_{doc_type}"] = selected_id.strip()
            st.rerun()

    confirm_key = f"kb_confirm_delete_{doc_type}"
    if confirm_key in st.session_state and st.session_state[confirm_key]:
        doc_to_delete = st.session_state[confirm_key]
        st.warning(f"⚠️ 确认删除文档 `{doc_to_delete}` 吗？此操作不可撤销。")
        c1, c2 = st.columns(2)
        with c1:
            if st.button("✅ 确认删除", type="primary", use_container_width=True, key=f"kb_confirm_yes_{doc_type}"):
                try:
                    deleted = rag_instance.delete_document(doc_to_delete, doc_type)
                    if deleted > 0:
                        st.toast(f"已删除 {deleted} 条切片", icon="🗑️")
                    else:
                        st.warning(f"未找到文档 {doc_to_delete}")
                except Exception as exc:
                    st.error(f"删除失败: {exc}")
                del st.session_state[confirm_key]
                st.rerun()
        with c2:
            if st.button("❌ 取消", use_container_width=True, key=f"kb_confirm_no_{doc_type}"):
                del st.session_state[confirm_key]
                st.rerun()


# ======================================================================
# 文件上传
# ======================================================================

def render_kb_upload(rag_instance: BasicRAG) -> None:
    """渲染知识文件上传区：支持 txt/md/pdf/docx，复用 DocumentParser。

    Args:
        rag_instance: BasicRAG 实例，调用 add_documents 入库
    """
    with st.expander("➕ 上传新知识", expanded=True):
        uploaded_files = st.file_uploader(
            "支持 TXT / Markdown / PDF / DOCX（PDF/DOCX 自动解析文本）",
            type=["txt", "md", "pdf", "docx"],
            accept_multiple_files=True,
            help="上传文件后点击下方按钮入库。PDF/DOCX 自动解析文本。",
            key="kb_uploader",
        )

        if st.button("📤 上传并入库", type="primary", use_container_width=True, key="kb_upload_btn"):
            if not uploaded_files:
                st.warning("请先选择文件")
                return

            success_count: int = 0
            fail_count: int = 0

            with st.spinner("正在解析并入库…"):
                for uf in uploaded_files:
                    try:
                        file_name: str = uf.name
                        suffix: str = os.path.splitext(file_name)[1].lower()

                        if suffix in (".txt", ".md"):
                            # 纯文本文件：直接读取
                            text: str = uf.read().decode("utf-8")
                        elif suffix == ".pdf":
                            # PDF：通过临时文件 + DocumentParser 解析
                            text = _parse_via_temp(uf, ".pdf")
                        elif suffix == ".docx":
                            # DOCX：通过临时文件 + DocumentParser 解析
                            text = _parse_via_temp(uf, ".docx")
                        else:
                            st.warning(f"不支持的文件格式: {file_name}")
                            fail_count += 1
                            continue

                        if not text or not text.strip():
                            st.warning(f"文件内容为空: {file_name}")
                            fail_count += 1
                            continue

                        rag_instance.add_documents(
                            [text],
                            metadatas=[{
                                "source": file_name,
                                "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                            }],
                            doc_type="spec",
                        )
                        success_count += 1
                    except Exception as exc:
                        st.error(f"处理失败 ({uf.name}): {exc}")
                        fail_count += 1

            if success_count > 0:
                st.toast(f"✅ 已入库 {success_count} 个文件", icon="✅")
                st.success(f"成功入库 {success_count} 个文件" + (f"，{fail_count} 个失败" if fail_count > 0 else ""))
                st.rerun()
            elif fail_count > 0:
                st.error(f"全部 {fail_count} 个文件处理失败")


# ======================================================================
# 内部辅助
# ======================================================================

def _parse_via_temp(uploaded_file: Any, suffix: str) -> str:
    """通过临时文件 + DocumentParser 解析 PDF/DOCX。

    Args:
        uploaded_file: Streamlit UploadedFile 对象
        suffix: 文件扩展名（含点，如 ".pdf"）

    Returns:
        提取的纯文本内容
    """
    import tempfile
    from core.parser import DocumentParser

    parser: DocumentParser = DocumentParser()
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(uploaded_file.read())
        tmp_path: str = tmp.name
    try:
        text: str | None = parser.parse(tmp_path)
        return text.strip() if text else ""
    finally:
        os.unlink(tmp_path)
