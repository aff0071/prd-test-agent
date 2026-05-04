"""
PRD Test Agent — Streamlit 入口文件。
负责页面配置、自定义 CSS，然后委托 ui/main.py 完成页面渲染。

启动方式：
    streamlit run ui/streamlit_app.py
"""

import sys
from pathlib import Path

# 项目根目录加入 sys.path，确保 from ui.main import main 能正常导入
_project_root = Path(__file__).resolve().parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

import streamlit as st

# ---- 页面配置（必须放在所有 st.* 调用之前）----
st.set_page_config(
    page_title="PRD Test Agent",
    page_icon="📋",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---- 自定义 CSS（深色主题设计体系 v2）----
st.markdown("""
<style>
  /* ============================================================
     设计 Token — CSS 自定义属性
     ============================================================ */
  :root {
    /* 主色调 */
    --color-primary: #5B9FE8;
    --color-primary-hover: #7AB8FF;
    --color-primary-muted: rgba(91, 159, 232, 0.12);
    /* 语义色 */
    --color-success: #4ADE80;
    --color-warning: #FBBF24;
    --color-danger: #F87171;
    --color-info: #A78BFA;
    /* 表面色（深度层级） */
    --surface-ground: #0E1117;
    --surface-card: #161820;
    --surface-elevated: #1C1F2A;
    --surface-overlay: #222533;
    /* 边框色 */
    --border-default: #2A2D3A;
    --border-hover: #4A90D9;
    --border-focus: #5B9FE8;
    /* 文字色 */
    --text-primary: #E8ECF1;
    --text-secondary: #9CA3AF;
    --text-muted: #6B7280;
    /* 间距（8px 网格） */
    --space-xs: 4px;
    --space-sm: 8px;
    --space-md: 16px;
    --space-lg: 24px;
    --space-xl: 32px;
    /* 圆角 */
    --radius-sm: 6px;
    --radius-md: 10px;
    --radius-lg: 14px;
    /* 阴影 */
    --shadow-sm: 0 1px 3px rgba(0,0,0,0.3);
    --shadow-md: 0 4px 12px rgba(0,0,0,0.4);
    --shadow-lg: 0 8px 24px rgba(0,0,0,0.5);
    /* 过渡 */
    --transition-fast: 150ms ease;
    --transition-normal: 250ms ease;
  }

  /* ============================================================
     全局基础
     ============================================================ */
  * { box-sizing: border-box; }
  body {
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
  }
  #MainMenu { visibility: hidden; }
  footer    { visibility: hidden; }

  /* ============================================================
     全局过渡动画基础设施
     ============================================================ */
  a, button, input, select, textarea, [role="button"] {
    transition: all var(--transition-fast);
  }

  @keyframes fadeInUp {
    from { opacity: 0; transform: translateY(12px); }
    to   { opacity: 1; transform: translateY(0); }
  }
  @keyframes pulse {
    0%, 100% { opacity: 1; }
    50%      { opacity: 0.6; }
  }
  @keyframes shimmer {
    0%   { background-position: -200% 0; }
    100% { background-position: 200% 0; }
  }

  /* ============================================================
     Scrollbar 全局
     ============================================================ */
  *::-webkit-scrollbar { width: 6px; height: 6px; }
  *::-webkit-scrollbar-track { background: transparent; }
  *::-webkit-scrollbar-thumb { background: var(--border-default); border-radius: 3px; }
  *::-webkit-scrollbar-thumb:hover { background: var(--border-hover); }
  *::-webkit-scrollbar-corner { background: transparent; }

  /* ============================================================
     卡片组件 .card
     ============================================================ */
  .card {
    background: var(--surface-card);
    border: 1px solid var(--border-default);
    border-radius: var(--radius-md);
    padding: var(--space-lg);
    margin-bottom: var(--space-md);
    box-shadow: var(--shadow-sm);
    transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
    position: relative;
    overflow: hidden;
  }
  .card:hover {
    border-color: var(--border-hover);
    box-shadow: var(--shadow-md);
  }
  .card::before {
    content: '';
    position: absolute;
    top: 0;
    left: 0;
    right: 0;
    height: 2px;
    background: linear-gradient(90deg, transparent, var(--color-primary), transparent);
    opacity: 0;
    transition: opacity var(--transition-normal);
  }
  .card:hover::before { opacity: 1; }

  /* ============================================================
     卡片变体 .doc-card
     ============================================================ */
  .doc-card {
    background: var(--surface-card);
    border: 1px solid var(--border-default);
    border-left: 3px solid var(--color-primary);
    border-radius: var(--radius-md);
    padding: 16px 20px;
    margin-bottom: 12px;
    box-shadow: var(--shadow-sm);
    transition: border-color var(--transition-fast), box-shadow var(--transition-fast), transform var(--transition-fast);
  }
  .doc-card:hover {
    border-left-color: var(--color-primary-hover);
    box-shadow: var(--shadow-md);
    transform: translateX(2px);
  }

  /* ============================================================
     统计徽章 .stat-badge
     ============================================================ */
  .stat-badge {
    display: inline-block;
    background: linear-gradient(135deg, var(--surface-card) 0%, var(--surface-elevated) 100%);
    border: 1px solid var(--border-default);
    border-radius: var(--radius-md);
    padding: var(--space-md) var(--space-lg);
    text-align: center;
    min-width: 80px;
    box-shadow: var(--shadow-sm);
    transition: border-color var(--transition-fast), transform var(--transition-fast);
  }
  .stat-badge:hover {
    border-color: var(--color-primary);
    transform: translateY(-2px);
  }
  .stat-badge .stat-number {
    background: linear-gradient(135deg, var(--text-primary), var(--color-primary-hover));
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    font-weight: 700;
    font-size: 1.5rem;
    display: block;
  }
  .stat-badge .stat-label {
    color: var(--text-secondary);
    font-size: 0.75rem;
    display: block;
    margin-top: 2px;
  }

  /* ============================================================
     按钮系统
     ============================================================ */
  .stButton > button {
    border-radius: var(--radius-sm);
    font-weight: 600;
    letter-spacing: 0.01em;
    transition: all var(--transition-fast);
  }
  .stButton > button:hover {
    transform: translateY(-1px);
    box-shadow: var(--shadow-md);
    filter: brightness(1.1);
  }
  .stButton > button:active {
    transform: translateY(0);
    box-shadow: var(--shadow-sm);
    filter: brightness(0.95);
  }
  button[kind="primary"] {
    background: linear-gradient(135deg, var(--color-primary) 0%, #3D7EC5 100%) !important;
    border: none !important;
  }
  button[kind="primary"]:hover {
    background: linear-gradient(135deg, var(--color-primary-hover) 0%, var(--color-primary) 100%) !important;
  }

  /* ============================================================
     输入框聚焦态
     ============================================================ */
  input:focus, textarea:focus,
  [data-baseweb="input"]:focus-within,
  [data-baseweb="textarea"]:focus-within {
    border-color: var(--border-focus) !important;
    box-shadow: 0 0 0 3px var(--color-primary-muted) !important;
    transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
  }
  ::placeholder { color: #5A6070 !important; opacity: 1; }

  /* ============================================================
     排版层级
     ============================================================ */
  .main-title {
    background: linear-gradient(135deg, var(--text-primary) 0%, var(--color-primary-hover) 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    font-size: 2rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    margin-bottom: 0;
  }
  .subtitle { color: var(--text-muted); font-size: 0.9rem; margin-top: -8px; }

  .section-title {
    font-size: 1rem;
    font-weight: 700;
    color: var(--text-primary);
    letter-spacing: 0.02em;
    text-transform: uppercase;
    margin-bottom: var(--space-md);
    padding-bottom: var(--space-sm);
    border-bottom: 1px solid var(--border-default);
  }

  .metric-value {
    font-variant-numeric: tabular-nums;
    font-feature-settings: "tnum";
  }

  /* ============================================================
     数据展示组件
     ============================================================ */
  [data-testid="stTable"] tr:hover td,
  [data-testid="stDataEditor"] tr:hover td {
    background: rgba(91, 159, 232, 0.06) !important;
    transition: background var(--transition-fast);
  }

  [data-testid="stProgress"] > div > div {
    background: linear-gradient(90deg, var(--color-primary), var(--color-primary-hover));
    border-radius: 4px;
    transition: width 0.6s ease;
  }

  [data-testid="stMetricValue"] {
    font-size: 2.25rem;
    font-weight: 800;
    color: var(--text-primary);
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
  }
  [data-testid="stMetricLabel"] {
    color: var(--text-secondary);
    font-size: 0.8rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }

  /* ============================================================
     得分徽章 .score-badge
     ============================================================ */
  .score-badge {
    display: inline-block;
    padding: 4px 12px;
    border-radius: 6px;
    font-weight: 700;
    font-size: 14px;
    transition: transform var(--transition-fast);
  }
  .score-badge:hover { transform: scale(1.05); }
  .score-high { background: linear-gradient(135deg, #1B3A2D, #0F2E1F); color: #4ADE80; }
  .score-mid  { background: linear-gradient(135deg, #3D3500, #2A2400); color: #FBBF24; }
  .score-low  { background: linear-gradient(135deg, #3D1A1A, #2A0F0F); color: #F87171; }

  /* ============================================================
     严重度标签
     ============================================================ */
  .severity-critical {
    color: #F87171;
    font-weight: 700;
    background: rgba(248, 113, 113, 0.1);
    padding: 2px 8px;
    border-radius: 4px;
  }
  .severity-major {
    color: #FBBF24;
    font-weight: 600;
    background: rgba(251, 191, 36, 0.1);
    padding: 2px 8px;
    border-radius: 4px;
  }
  .severity-minor {
    color: #A78BFA;
    font-weight: 500;
    background: rgba(167, 139, 250, 0.1);
    padding: 2px 8px;
    border-radius: 4px;
  }

  /* ============================================================
     空状态 / 加载态
     ============================================================ */
  .pulse-icon { animation: pulse 2s ease-in-out infinite; }

  [data-testid="stStatus"] {
    border-left: 3px solid var(--color-primary);
    border-radius: var(--radius-md);
    background: var(--surface-card);
  }

  /* ============================================================
     Tab 导航栏深色主题
     ============================================================ */
  .stTabs [data-baseweb="tab-list"] {
    border-bottom: 1px solid var(--border-default);
  }
  .stTabs [data-baseweb="tab"] {
    background-color: transparent;
    color: var(--text-secondary);
    border-radius: 8px 8px 0 0;
  }
  .stTabs [data-baseweb="tab"][aria-selected="true"] {
    background-color: var(--surface-card);
    color: var(--text-primary);
  }

  /* ============================================================
     固定高度容器滚动条（Streamlit 嵌套容器）
     ============================================================ */
  div[data-testid="stVerticalBlock"] div[data-testid="stVerticalBlock"] ::-webkit-scrollbar {
    width: 6px;
  }
  div[data-testid="stVerticalBlock"] div[data-testid="stVerticalBlock"] ::-webkit-scrollbar-track {
    background: var(--surface-ground);
  }
  div[data-testid="stVerticalBlock"] div[data-testid="stVerticalBlock"] ::-webkit-scrollbar-thumb {
    background: var(--border-default);
    border-radius: 3px;
  }
</style>
""", unsafe_allow_html=True)

# ---- 委托主控模块渲染 ----
from ui.main import main

if __name__ == "__main__":
    main()
