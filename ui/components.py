"""
可复用 UI 组件 — 所有渲染函数参数化，不直接依赖 st.session_state。
由 ui/main.py 调用这些函数来渲染页面，自身只保留流程编排。
"""

import io
import json
from typing import Any

import pandas as pd
import streamlit as st
import yaml


# ======================================================================
# 数据转换（供组件内部和调用方共用）
# ======================================================================

def cases_to_df(cases: list[dict[str, Any]]) -> pd.DataFrame:
    """将用例列表转换为 DataFrame，steps 合并为换行分隔字符串。

    Args:
        cases: 用例字典列表，每条含 title / steps / expected_result / priority

    Returns:
        包含序号/标题/优先级/测试步骤/预期结果的 DataFrame
    """
    rows: list[dict[str, Any]] = []
    for i, c in enumerate(cases):
        steps_str: str = "\n".join(
            f"{j}. {s}" for j, s in enumerate(c.get("steps", []), 1)
        )
        rows.append({
            "序号": i + 1,
            "标题": c.get("title", ""),
            "优先级": c.get("priority", ""),
            "测试步骤": steps_str,
            "预期结果": c.get("expected_result", ""),
        })
    return pd.DataFrame(rows)


def df_to_cases(df: pd.DataFrame) -> list[dict[str, Any]]:
    """编辑后的 DataFrame → 用例列表，steps 从换行文本还原为 list。

    Args:
        df: 用户在 data_editor 中编辑后的 DataFrame

    Returns:
        结构化的用例字典列表
    """
    cases: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        steps: list[str] = [
            s.strip() for s in str(row["测试步骤"]).split("\n") if s.strip()
        ]
        clean_steps: list[str] = []
        for s in steps:
            parts: list[str] = s.split(". ", 1)
            clean_steps.append(parts[1] if len(parts) == 2 else s)
        cases.append({
            "title": str(row.get("标题", "")),
            "steps": clean_steps,
            "expected_result": str(row.get("预期结果", "")),
            "priority": str(row.get("优先级", "P1")),
        })
    return cases


# ======================================================================
# 导出数据生成
# ======================================================================

def _make_export_data(df: pd.DataFrame) -> dict[str, tuple[str, bytes | str, str]]:
    """预生成 5 种格式的导出数据。

    Args:
        df: 用例 DataFrame

    Returns:
        {格式标签: (文件名, 数据内容, MIME 类型)}
    """
    # Excel
    excel_buf: io.BytesIO = io.BytesIO()
    with pd.ExcelWriter(excel_buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="测试用例")

    # CSV（UTF-8 BOM 防 Excel 乱码）
    csv_buf: io.BytesIO = io.BytesIO()
    csv_buf.write("﻿".encode("utf-8"))
    csv_buf.write(df.to_csv(index=False).encode("utf-8"))

    # JSON
    json_str: str = json.dumps(
        df_to_cases(df), ensure_ascii=False, indent=2
    )

    # YAML
    yaml_str: str = yaml.dump(
        df_to_cases(df),
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )

    # Markdown
    md_lines: list[str] = [
        "| 序号 | 标题 | 优先级 | 测试步骤 | 预期结果 |",
        "|------|------|--------|----------|----------|",
    ]
    for _, row in df.iterrows():
        title: str = str(row["标题"]).replace("|", "\\|")
        steps: str = str(row["测试步骤"]).replace("\n", "<br>").replace("|", "\\|")
        expected: str = str(row["预期结果"]).replace("|", "\\|")
        md_lines.append(
            f"| {row['序号']} | {title} | {row['优先级']} | {steps} | {expected} |"
        )

    return {
        "Excel": (
            "test_cases.xlsx",
            excel_buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
        "CSV": ("test_cases.csv", csv_buf.getvalue(), "text/csv"),
        "JSON": ("test_cases.json", json_str, "application/json"),
        "YAML": ("test_cases.yaml", yaml_str, "application/x-yaml"),
        "Markdown": ("test_cases.md", "\n".join(md_lines), "text/markdown"),
    }


# ======================================================================
# 渲染组件
# ======================================================================

def render_test_case_table(
    cases: list[dict[str, Any]],
    key: str = "case_editor",
) -> list[dict[str, Any]] | None:
    """渲染可编辑测试用例表格（st.data_editor）。

    Args:
        cases: 当前用例列表
        key: st.data_editor 的唯一 key，避免多实例冲突

    Returns:
        编辑后的用例列表，无变更时返回 None（调用方据此判断是否更新 session_state）
    """
    if not cases:
        return None
    st.markdown("### 测试用例")
    df: pd.DataFrame = cases_to_df(cases)
    edited_df: pd.DataFrame = st.data_editor(
        df,
        column_config={
            "序号": st.column_config.NumberColumn(disabled=True, width="small"),
            "标题": st.column_config.TextColumn(width="medium"),
            "优先级": st.column_config.SelectboxColumn(
                options=["P0", "P1", "P2"], width="small"
            ),
            "测试步骤": st.column_config.TextColumn(width="large"),
            "预期结果": st.column_config.TextColumn(width="medium"),
        },
        hide_index=True,
        use_container_width=True,
        num_rows="dynamic",
        key=key,
    )
    if not edited_df.equals(df):
        return df_to_cases(edited_df)
    return None


def render_export_buttons(cases: list[dict[str, Any]]) -> None:
    """渲染 5 个并列导出下载按钮（Excel / CSV / JSON / YAML / Markdown）。

    Args:
        cases: 待导出的用例列表
    """
    if not cases:
        return
    st.markdown(
        '<p style="color:var(--text-secondary);font-size:0.85rem;font-weight:600;margin-bottom:4px;">📥 导出格式</p>',
        unsafe_allow_html=True,
    )
    df: pd.DataFrame = cases_to_df(cases)
    exports: dict[str, tuple[str, bytes | str, str]] = _make_export_data(df)
    cols: list[Any] = st.columns(5)
    for i, (label, (fname, data, mime)) in enumerate(exports.items()):
        with cols[i]:
            st.download_button(
                label=label,
                data=data,
                file_name=fname,
                mime=mime,
                use_container_width=True,
            )


def render_critic_report(report: dict[str, Any]) -> None:
    """渲染 Critic 评审报告：五维评分进度条 + 问题列表 + 改进建议。

    Args:
        report: CriticAgent.review() 返回的评审报告字典
    """
    if not report:
        return
    st.markdown("### 评审报告")

    # 五维评分维度定义
    _ALL_DIMENSIONS: list[tuple[str, str, str]] = [
        ("coverage_score", "需求覆盖度", "是否覆盖所有功能点及正常/异常/边界流程"),
        ("logic_score", "逻辑自洽性", "用例间有无矛盾，步骤顺序是否合理"),
        ("dedup_score", "用例去重性", "是否存在重复或高度相似的冗余用例"),
        ("compliance_score", "规范合规性", "标题是否清晰、步骤可执行、优先级合理"),
        ("reference_score", "标准用例参考度", "与标准/黄金用例的覆盖偏差"),
    ]
    DIMENSIONS = [
        d for d in _ALL_DIMENSIONS
        if not (d[0] == "reference_score" and report.get("_hide_reference"))
    ]

    overall: float = float(report.get("overall_score", 0))
    # 分数颜色标识：≥7 绿 🟢 / 4-6 黄 🟡 / ≤3 红 🔴
    if overall >= 7:
        score_emoji: str = "🟢"
    elif overall >= 4:
        score_emoji = "🟡"
    else:
        score_emoji = "🔴"
    st.metric("综合质量评分", f"{overall}/10", delta=score_emoji)
    st.markdown('<div style="margin-bottom:-12px;"></div>', unsafe_allow_html=True)

    st.markdown("##### 五维评分")
    ABBREVIATIONS: list[str] = ["覆盖度", "逻辑", "去重", "规范", "参考"][:len(DIMENSIONS)]
    for idx, (key, label, hint) in enumerate(DIMENSIONS):
        score: float = float(report.get(key, 0))
        pct: float = min(score / 10.0, 1.0)
        # 颜色逻辑：≥7 绿 / 4-6 黄 / ≤3 红
        if pct >= 0.7:
            bar_color: str = "linear-gradient(90deg, #4ADE80, #22C55E)"
        elif pct >= 0.4:
            bar_color = "linear-gradient(90deg, #FBBF24, #F59E0B)"
        else:
            bar_color = "linear-gradient(90deg, #F87171, #EF4444)"
        st.markdown(
            f'<div style="margin-bottom:8px;">'
            f'<span style="font-weight:600;">{label}</span> '
            f'<span style="color:#9CA3AF;font-size:0.85em;">{score}/10</span>'
            f'<span style="color:#6B7280;font-size:0.75em;margin-left:8px;">{hint}</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
        st.progress(pct, text=ABBREVIATIONS[idx] if idx < len(ABBREVIATIONS) else "")
        st.markdown('<div style="height:4px;"></div>', unsafe_allow_html=True)

    # 问题列表（按 severity 分色展示）
    issues: list[dict[str, Any]] = report.get("issues", [])
    if issues:
        with st.expander(f"⚠️ 发现问题（{len(issues)} 项）", expanded=False):
            for iss in issues:
                sev: str = iss.get("severity", "minor")
                case_idx: Any = iss.get("case_index", "?")
                desc: str = iss.get("description", "")
                suggestion: str = iss.get("suggestion", "无")

                # 按严重程度分色渲染：critical → 红色 / major → 黄色 / minor → 蓝色
                if sev == "critical":
                    with st.container(border=True):
                        st.error(
                            f"🔴 **CRITICAL — 用例#{case_idx}**\n\n"
                            f"{desc}\n\n"
                            f"*改进建议: {suggestion}*"
                        )
                elif sev == "major":
                    with st.container(border=True):
                        st.warning(
                            f"🟡 **MAJOR — 用例#{case_idx}**\n\n"
                            f"{desc}\n\n"
                            f"*改进建议: {suggestion}*"
                        )
                else:
                    with st.container(border=True):
                        st.info(
                            f"🟣 **MINOR — 用例#{case_idx}**\n\n"
                            f"{desc}\n\n"
                            f"*改进建议: {suggestion}*"
                        )
    else:
        st.success("✅ 未发现明显问题，用例质量良好")

    # 改进建议
    summary: str = report.get("improvement_summary", "")
    if summary:
        with st.expander("💡 改进建议", expanded=False):
            st.info(summary)


def render_source_panel(search_meta: dict[str, Any] | None) -> None:
    """渲染知识库片段溯源折叠面板。

    展示形式：顶部来源文件 header + 每条片段以蓝色 st.info 卡片独立展示。

    Args:
        search_meta: generator.last_search_results（ChromaDB query 格式）
    """
    if not search_meta:
        return
    with st.expander("本次生成参考的知识库片段", expanded=False):
        docs: list[str] = search_meta.get("documents", [[]])[0]
        metas: list[dict[str, Any]] = search_meta.get("metadatas", [[]])[0]
        distances: list[float] = search_meta.get("distances", [[]])[0]
        if not docs:
            st.caption("（本次生成未使用知识库片段）")
        else:
            # 收集去重的来源文件名
            sources: list[str] = []
            seen: set[str] = set()
            for i in range(len(docs)):
                src: str = (
                    metas[i].get("source", "未知")
                    if i < len(metas)
                    else "未知"
                )
                if src not in seen:
                    sources.append(src)
                    seen.add(src)
            # 来源 header
            joined_sources: str = " & ".join(sources)
            st.markdown(f"**📄 引用来源:** {joined_sources}")

            st.caption(f"共检索到 {len(docs)} 条相关片段：")
            for i, doc in enumerate(docs):
                source: str = (
                    metas[i].get("source", "未知") if i < len(metas) else "未知"
                )
                chunk_idx: Any = (
                    metas[i].get("chunk_index", "?") if i < len(metas) else "?"
                )
                coll: str = (
                    metas[i].get("collection", "") if i < len(metas) else ""
                )
                dist: float | None = distances[i] if i < len(distances) else None
                label_parts: list[str] = [f"`{source}` 片段#{chunk_idx}"]
                if coll:
                    label_parts.append(f"库:{coll}")
                if dist is not None:
                    label_parts.append(f"距离 {dist:.4f}")
                # 标签行
                frag_label: str = f"**#{i + 1}** " + " · ".join(label_parts)
                # 片段预览
                preview: str = doc[:200].replace("\n", " ")
                if len(doc) > 200:
                    preview += "…"
                # 蓝色 info 卡片展示
                st.info(f"{frag_label}\n\n---\n\n{preview}")


def render_empty_state() -> None:
    """渲染空状态占位卡片，引导用户输入需求并点击生成。"""
    st.markdown(
        '<div class="card" style="text-align:center;color:#6B7280;">'
        '<p class="pulse-icon" style="font-size:4rem;margin:0;">📋</p>'
        '<p style="font-size:1.1rem;color:#E8ECF1;font-weight:600;margin:16px 0 4px;">开始生成测试用例</p>'
        '<p style="font-size:0.85rem;color:#6B7280;margin:0;">在左侧输入需求描述，上传参考文档，点击生成按钮</p>'
        '<div style="display:flex;justify-content:center;gap:24px;margin-top:20px;color:#4A5568;font-size:0.8rem;">'
        '<div style="text-align:center;"><span style="font-size:1.5rem;display:block;">📝</span>输入需求</div>'
        '<div style="text-align:center;"><span style="font-size:1.5rem;display:block;">🔍</span>RAG检索</div>'
        '<div style="text-align:center;"><span style="font-size:1.5rem;display:block;">✨</span>AI生成</div>'
        '</div>'
        '</div>',
        unsafe_allow_html=True,
    )


def render_chat_history(chat_history: list[dict[str, str]]) -> None:
    """渲染聊天历史，每条消息以 Streamlit 聊天气泡样式展示。

    Args:
        chat_history: [{"role": "user"|"assistant", "content": "..."}, ...]
    """
    if not chat_history:
        return
    for msg in chat_history:
        role: str = msg.get("role", "user")
        content: str = msg.get("content", "")
        if role == "user":
            st.chat_message("user").write(content)
        else:
            st.chat_message("assistant").write(content)
            st.markdown('<div style="height:4px;"></div>', unsafe_allow_html=True)


def render_think_chain(content: str) -> None:
    """渲染 AI 思维链/分析过程展示区。

    Args:
        content: 思维链文本（由 generator 流程写入 session_state.think_chain）
    """
    if not content:
        return
    with st.expander("🧠 AI 分析过程", expanded=True):
        st.markdown(
            f'<div style="background:linear-gradient(135deg, #1A1C23, #1C1F2A);'
            f'border:1px solid var(--border-default);'
            f'border-radius:var(--radius-md);padding:16px;'
            f'color:var(--text-secondary);font-size:0.9rem;line-height:1.6;'
            f'border-left:3px solid var(--color-primary);">'
            f'{content}</div>',
            unsafe_allow_html=True,
        )


def render_score_badge(label: str, score: float) -> None:
    """渲染得分徽章 HTML（深色主题色）。

    Args:
        label: 评分维度名称
        score: 0-100 的百分制得分
    """
    if score >= 70:
        css: str = "score-high"
    elif score >= 40:
        css = "score-mid"
    else:
        css = "score-low"
    st.markdown(
        f'<span class="score-badge {css}">{label}: {score}</span>',
        unsafe_allow_html=True,
    )
