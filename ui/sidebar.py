"""
侧边栏配置中心 — API Key 输入、模型状态、清空工作台。

重构：从原来的 collapsed expander 升级为 expanded sidebar，
API Key 可直接在侧边栏输入，工作台支持一键清空。
"""

import os
from typing import Any

import streamlit as st


def render_sidebar() -> tuple[str, bool, bool]:
    """渲染侧边栏配置中心，返回 (api_key, use_knowledge, use_history)。

    侧边栏内容：
    - API Key 密码输入框（value 从 .env 读取）
    - 模型与 API 地址状态展示
    - 清空工作台按钮（保留需求文本和 RAG 模式）

    Returns:
        api_key: 当前使用的 API Key（用户输入或 .env 中的值）
        use_knowledge: 是否启用企业知识库检索（默认 True，留待指令块3）
        use_history: 是否启用历史用例检索（默认 True，留待指令块3）
    """
    with st.sidebar:
        st.markdown(
            '<p class="section-title">⚙️ 配置中心</p>',
            unsafe_allow_html=True,
        )

        # ---- API Key 输入区 ----
        st.caption("DeepSeek API Key")
        api_key: str = st.text_input(
            "API Key",
            value=os.getenv("LLM_API_KEY", ""),
            type="password",
            help="输入 DeepSeek API Key，留空则使用 .env 中的配置",
            key="sidebar_api_key",
        )

        # ---- API Key 状态检测 ----
        if api_key:
            st.success(f"模型: {os.getenv('LLM_MODEL', 'N/A')}")
            st.caption(f"API: {os.getenv('LLM_BASE_URL', 'N/A')}")
        else:
            st.error("未检测到 LLM_API_KEY，请配置")

        st.divider()

        # ---- 清空工作台 ----
        if st.button(
            "🗑️ 清空工作台",
            type="secondary",
            use_container_width=True,
            help="清空测试用例、评审报告、聊天历史、思维链。保留需求文本和RAG模式。",
            key="clear_workspace_btn",
        ):
            _clear_workspace()
            st.toast("工作台已清空", icon="🗑️")

        # ---- RAG 开关（UI 占位，指令块3 接入实际逻辑）----
        use_knowledge: bool = True
        use_history: bool = True

        return api_key, use_knowledge, use_history


def render_env_config() -> None:
    """渲染环境配置展开面板：仅显示模型详细信息。

    API Key 状态验证已迁移至侧边栏 render_sidebar()，
    此处精简为模型与 API 地址信息展示。
    调用位置：左栏底部，溯源面板与聊天框之间。
    """
    with st.expander("环境配置", expanded=False):
        api_key: str = os.getenv("LLM_API_KEY", "")
        if api_key:
            st.caption(f"模型: {os.getenv('LLM_MODEL', 'N/A')}")
            st.caption(f"API: {os.getenv('LLM_BASE_URL', 'N/A')}")
        else:
            st.caption("请在侧边栏配置 API Key")


# ======================================================================
# 内部辅助
# ======================================================================

def _clear_workspace() -> None:
    """清空工作台：清除用例/评审/聊天/思维链，保留需求文本和RAG模式。"""
    _keys_to_clear: list[str] = [
        "test_cases",
        "report",
        "chat_history",
        "think_chain",
        "generation_done",
        "search_meta",
        "golden_case_input",
    ]
    _defaults: dict[str, Any] = {
        "test_cases": [],
        "report": None,
        "chat_history": [],
        "think_chain": "",
        "generation_done": False,
        "search_meta": None,
        "golden_case_input": "",
    }
    for key in _keys_to_clear:
        if key in st.session_state:
            st.session_state[key] = _defaults.get(key)
