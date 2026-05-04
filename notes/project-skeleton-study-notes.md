# 项目骨架学习笔记：目录划分、模块职责与开发顺序

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：项目架构与配置管理，定义分层设计与模块职责
> **简历价值**：体现架构设计思维、配置分层管理、工程化意识

---

## 1. 当前项目目录结构

```
prd-test-agent/
├── config/
│   ├── __init__.py              # 包声明
│   ├── prompts.py               # PromptManager：所有 LLM Prompt 模板统一管理
│   └── settings.py              # 全局配置中心：16个超参 + 三级优先级体系
│
├── core/
│   ├── __init__.py              # 包声明：使 core/ 成为可导入的 Python 包
│   ├── parser.py                # DocumentParser：PDF / DOCX 文本提取
│   ├── rag_basic.py             # BasicRAG：BM25+向量混合检索 + RRF融合 + LLM重排
│   ├── two_layer_rag.py         # TwoLayerRAG：向量粗筛 + LLM精排双层漏斗
│   ├── generator.py             # TestCaseGenerator：RAG检索 + LLM生成流水线
│   ├── critic_agent.py          # CriticAgent：多维度对抗评审 + 事实核查
│   └── llm_api.py               # LLM统一调用接口：OpenAI兼容 + 重试 + 单例
│
├── ui/
│   ├── __init__.py
│   ├── main.py                  # 主控模块：双栏人机共创流程编排
│   ├── components.py            # UI组件：表格/导出/溯源/思维链渲染
│   ├── sidebar.py               # 侧边栏：API Key配置 + RAG模式切换
│   └── knowledge_base.py        # 知识库管理：上传/统计/文档列表
│
├── notes/                       # 学习笔记（本目录，不参与运行时）
├── chroma_db/                   # ChromaDB 持久化数据（运行时生成，已 gitignore）
├── requirements.txt             # 依赖声明
├── streamlit_app.py             # Streamlit 入口文件
├── venv/                        # Python 虚拟环境（已 gitignore）
└── .env                         # 环境变量配置（已 gitignore）
```

**设计原则：**

- **`core/` 是纯 Python 库**：不依赖任何 Web 框架，所有功能通过类暴露，可被 CLI、Web、脚本等多种入口调用
- **`ui/` 是薄的 UI 壳**：只负责 Streamlit 组件渲染和用户交互，业务逻辑全部委托给 `core/`
- **`config/` 是配置辐射源**：所有模块统一从这里读取 Prompt 模板和运行参数
- **`notes/` 与代码分离**：学习笔记不参与运行时，只给开发者阅读，不会被打包进部署产物

---

## 2. 模块职责

### 2.1 `core/parser.py` — 文档解析层

```
职责：把异构的文档格式统一为纯文本字符串
输入：文件路径（.pdf 或 .docx）
输出：str（纯文本）
```

**公开 API：**

| 成员 | 类型 | 说明 |
|------|------|------|
| `SUPPORTED_SUFFIXES` | 类属性 | `{".pdf", ".docx"}`，白名单 |
| `parse(file_path)` | 方法 | 自动判断后缀，分派到对应私有方法 |
| `_parse_pdf(path)` | 私有方法 | pdfplumber 提取 |
| `_parse_docx(path)` | 私有方法 | python-docx 提取 |

**调用方只需要知道一个方法：`parse(file_path)`。** 不需要了解 PDF 和 DOCX 的提取细节。

### 2.2 `core/rag_basic.py` — 检索增强层

```
职责：把文本变成可语义检索的知识库
输入：文本列表（str）+ 可选的元数据（dict）
查询：自然语言问题（str）
输出：Top-K 最相关的文本片段及其距离分
```

**公开 API：**

| 成员 | 类型 | 说明 |
|------|------|------|
| `__init__(persist_dir, chunk_size, chunk_overlap)` | 构造器 | 可配置所有核心参数 |
| `add_documents(texts, metadatas=None)` | 方法 | 切片 → 嵌入 → 存储，返回 chunk 数 |
| `search(query, top_k=5)` | 方法 | 语义检索，返回 `{ids, documents, distances}` |
| `add_file(file_path)` | 方法 | 一站式：解析 + 入库（内部调用 DocumentParser） |
| `count` | property | 返回库中当前 chunk 总数 |

**`add_file()` 是关键组合点**：它内部 `from core.parser import DocumentParser`，将两个模块串联成完整链路。

### 2.3 模块依赖关系

```
┌──────────────────────┐
│     app.py (未来)      │  ← Streamlit UI 层
│  用户交互 / 界面渲染    │
└──────────┬───────────┘
           │ 依赖
           ▼
┌──────────────────────┐
│   core/rag_basic.py  │  ← 检索增强层
│  BasicRAG            │     调用 DocumentParser.add_file()
│  切片 / 嵌入 / 检索   │
└──────────┬───────────┘
           │ 依赖（仅 add_file 方法）
           ▼
┌──────────────────────┐
│   core/parser.py     │  ← 文档解析层
│  DocumentParser      │     不依赖任何本项目的其他模块
│  PDF / DOCX → 纯文本  │
└──────────────────────┘

依赖方向：app → RAG → Parser（单向，无循环依赖）
每层可以独立 import、独立测试、独立使用
```

---

## 3. `core/__init__.py` 的角色

当前 `core/__init__.py` 是空文件，它只有一个作用：**让 `core/` 成为一个 Python 包**，使以下导入成为可能：

```python
from core.parser import DocumentParser   # ✅ 包内导入
from core.rag_basic import BasicRAG      # ✅ 包内导入
```

如果需要在 `__init__.py` 中**重导出**（为调用方提供更短的导入路径），可以改为：

```python
# 未来可选：缩短外部导入路径
from core.parser import DocumentParser
from core.rag_basic import BasicRAG

__all__ = ["DocumentParser", "BasicRAG"]
```

这样外部就可以写 `from core import DocumentParser` 而非 `from core.parser import DocumentParser`。但目前保持空文件，因为两个类的导入路径已经足够清晰。

---

## 4. Streamlit 入口设计（规划）

### 4.1 为什么选 Streamlit

| 标准 | Streamlit | Flask / FastAPI | Gradio |
|------|-----------|-----------------|--------|
| Python 代码量 | 极少（纯 Python，无 HTML/CSS/JS） | 多（需要模板/路由/序列化） | 中等 |
| 文件上传 | 一行 `st.file_uploader()` | 需要前端 + 后端配合 | 一行 |
| 即时渲染 | 每次交互自动重跑脚本 | 需要 AJAX / WebSocket | 每次交互自动重跑 |
| 调试 | `st.write()` 打印一切 | 需要浏览器 DevTools | `gr.Info()` |
| 适合场景 | 内部工具 / 原型 / 演示 | 生产 API / 复杂前端 | ML 模型演示 |

对于 PRD 测试 Agent 这种**内部原型工具**，Streamlit 是最优解：零前端代码、文件上传/文本展示/检索结果只需几行 Python。

### 4.2 页面设计（单页模式）

```
┌──────────────────────────────────────────────────────┐
│  PRD Test Agent                                       │
│  ───────────────────────────────────                  │
│                                                       │
│  ┌─ 📄 上传文档 ──────────────────────────────────┐  │
│  │  [ 选择文件 ] 支持 .pdf / .docx                  │  │
│  │  已上传: report.pdf  ✓ 已解析                    │  │
│  └────────────────────────────────────────────────┘  │
│                                                       │
│  ┌─ 📚 知识库状态 ────────────────────────────────┐  │
│  │  共 23 个切片  |  最近更新: 2026-05-02 22:10    │  │
│  │  [ 清空知识库 ]                                  │  │
│  └────────────────────────────────────────────────┘  │
│                                                       │
│  ┌─ 🔍 语义检索 ──────────────────────────────────┐  │
│  │  [ 输入查询...                    ] [ 搜索 ]    │  │
│  │                                                   │  │
│  │  Top 3 结果:                                      │  │
│  │  ┌──────────────────────────────────────────┐    │  │
│  │  │ #1 距离 0.25  [来源: report.pdf p.3]      │    │  │
│  │  │ PDF parsing extracts text by...           │    │  │
│  │  └──────────────────────────────────────────┘    │  │
│  │  ┌──────────────────────────────────────────┐    │  │
│  │  │ #2 距离 0.61  [来源: report.pdf p.1]      │    │  │
│  │  │ python-docx reads the XML...              │    │  │
│  │  └──────────────────────────────────────────┘    │  │
│  └──────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────┘
```

### 4.3 关键代码骨架（伪代码）

```python
import streamlit as st
from core.parser import DocumentParser
from core.rag_basic import BasicRAG

# ---- 初始化（只跑一次）----
if "rag" not in st.session_state:
    st.session_state.rag = BasicRAG(persist_dir="./chroma_db")

# ---- 侧边栏：上传 ----
with st.sidebar:
    uploaded = st.file_uploader("上传文档", type=["pdf", "docx"])
    if uploaded:
        # 保存临时文件 → 解析 → 入库
        with open(f"/tmp/{uploaded.name}", "wb") as f:
            f.write(uploaded.read())
        st.session_state.rag.add_file(f"/tmp/{uploaded.name}")
        st.success(f"已入库: {uploaded.name}")

# ---- 主区域：搜索 ----
query = st.text_input("输入查询...")
if query:
    result = st.session_state.rag.search(query, top_k=5)
    for i, (doc, dist) in enumerate(zip(result["documents"][0],
                                         result["distances"][0])):
        st.markdown(f"**#{i+1}** 距离 {dist:.4f}")
        st.text(doc[:300])
```

**设计要点：**
- `st.session_state` 缓存 RAG 实例，避免每次交互都重新加载嵌入模型
- `add_file()` 封装了解析→切片→嵌入→存储的完整链路
- Streamlit 的自动重跑机制保证了：上传即入库、搜索即返回

---

## 5. 开发顺序考量

### 5.1 实际开发顺序

```
第 1 步: core/parser.py     ← 文档解析（最底层，无依赖）
第 2 步: core/rag_basic.py  ← 检索增强（依赖 parser）
第 3 步: app.py             ← Web 入口（依赖前两个模块）
第 4 步: （未来）eval / 测试
```

### 5.2 为什么这个顺序

**原则：从底层向上构建，每一步都可以独立验证。**

| 顺序 | 模块 | 独立可验证？ | 验证方式 |
|------|------|-------------|----------|
| 1 | parser | ✓ | 给一个 PDF，打印 `parse()` 输出的文本 |
| 2 | rag_basic | ✓ | 给几条文本，`add_documents()` 后 `search()`，检查 Top-5 是否合理 |
| 3 | app | ✓ | 浏览器中上传文件、输入查询，体验完整链路 |
| 4 | eval | ✗（依赖全部） | 标注测试集，计算 Recall@K / MRR |

**反例**：如果先写 app.py，会发现既没有 parser（文件上传后无法解析），也没有 RAG（解析完无法检索）。两端都阻塞，无法验证任何东西。

### 5.3 关键设计决策：Parser 和 RAG 的耦合方式

```python
# rag_basic.py 中
def add_file(self, file_path: str) -> int:
    from core.parser import DocumentParser  # ← 延迟导入，不写在文件顶部
    parser = DocumentParser()
    text = parser.parse(file_path)
    return self.add_documents([text], metadatas=[{"source": Path(file_path).name}])
```

**Parser 是 RAG 的可选依赖，不是强依赖。** 

- `add_documents()` 可以直接接收纯文本，不依赖 Parser
- 只有 `add_file()` 才需要 Parser
- 延迟导入确保：只使用 `add_documents()` 的场景不需要安装 pdfplumber/python-docx

---

## 关键要点

1. **`core/` 是库，`app.py` 是壳**：业务逻辑与 UI 彻底分离，换框架只换一个文件
2. **依赖单向**：`app → RAG → Parser`，无循环依赖，每层独立可测
3. **Parser 和 RAG 通过 `add_file()` 组合**，其余接口各自独立，耦合点最小化
4. **Streamlit 选型理由**：零前端代码、文件上传/搜索结果一行渲染、`session_state` 管理长生命周期对象
5. **自底向上开发**：每一步都能独立验证，不会被未实现的底层阻塞

---

## 配置架构升级

### 为什么需要 config/ 目录？

项目发展到 7 个模块后，出现了一个问题：LLM Prompt 和配置参数散落在 5 个文件中，改一个 prompt 要翻多个文件，同一个语义的参数在不同模块可能用不同默认值。

`config/` 目录就是为解决「散落」问题而生的：

```
config/
├── __init__.py    # 包声明
├── prompts.py     ← 所有 LLM Prompt 模板
└── settings.py    ← 所有固定参数、超参、模型名
```

### settings.py 的架构价值

`settings.py` 不是简单地把常量搬到一个文件——它引入了**三级优先级配置体系**：

```
Shell 环境变量（最高优先）
    │
    ▼
.env 文件（方便本地开发）
    │
    ▼
代码默认值（兜底保证不崩溃）
```

每一层都是一道防线：什么都没配，用默认值跑；想自定义，写 `.env`；CD 流水线想注入，设环境变量。改动不需要重新部署代码。

配置项清单（16 项）：

| 分组 | 配置项 | 默认值 |
|------|--------|--------|
| LLM | `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_MAX_RETRIES`, `LLM_RETRY_DELAY` | DeepSeek + 重试2次 |
| Embedding | `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` |
| RAG | `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP`, `RAG_TOP_K`, `RAG_COARSE_K`, `RAG_COLLECTION_NAME` | 500/50/5/20/documents |
| Generation | `GENERATOR_TEMPERATURE` | 0.1 |
| Rerank | `RERANK_TEMPERATURE` | 0.0 |
| Critic | `CRITIC_TEMPERATURE`, `CRITIC_MAX_ATTEMPTS` | 0.1/2 |

### prompts.py 的架构价值

`PromptManager` 是一个纯工具类（全是 `@classmethod`，不需要实例化），提供两个 API：

- `get_prompt(name, **kwargs)` — 获取单个模板并填充变量
- `get_messages(name, **kwargs)` — 获取完整的 `[system, user]` 消息列表

所有 prompt 模板以 `{name}_{role}` 命名约定存储在类字典中（如 `generator_system` / `generator_user`），命名即文档，一眼就知道每个模板的用途。

### 架构影响

引入 `config/` 后，项目模块依赖图从：

```
generator → llm_api
two_layer_rag → rag_basic, llm_api
critic_agent → llm_api
```

变为：

```
config/ ←── 所有模块统一依赖
    │
    ├── generator
    ├── two_layer_rag
    ├── critic_agent
    ├── llm_api
    └── rag_basic
```

`config/` 成为唯一的"配置辐射源"——所有模块从这里读 prompt 和参数，单一事实来源。

---

## 项目踩坑与复盘

### 踩坑1：新增模块后忘记更新配置依赖

项目从3个模块扩展到7个模块（+generator, +critic_agent, +two_layer_rag, +llm_api）后，配置参数散落在5个文件中——同一个语义的参数在不同模块用不同的默认值。

**解决：** 引入`config/settings.py`作为统一配置源（16个超参），`config/prompts.py`管理全部Prompt模板。所有模块从config/导入，消除"各模块各自定义默认值"的散落问题。

### 踩坑2：模块拆分时的循环依赖

将原`rag_basic.py`中的`add_file()`调用Parser时，需要考虑是否会导致循环导入（Parser ← RAG ← Parser）。

**解决：** 采用延迟导入（`from core.parser import DocumentParser`写在方法内部而非文件顶部），确保Parser是RAG的可选依赖而非强依赖。只有调用`add_file()`时才加载Parser。

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 设计自底向上的分层架构（core库 → ui壳 → config配置中心），模块间单向依赖、独立可测 |
| 2 | 实现配置三级优先级体系（环境变量 > .env > 默认值），16个超参可无代码调整 |
| 3 | PromptManager模板化设计消除Prompt与业务代码耦合，支持3组Prompt统一管理 |
| 4 | 通过延迟导入规避模块间循环依赖，保障架构可扩展性 |

**技术栈标签：** `分层架构` · `配置管理` · `PromptManager` · `延迟导入` · `关注点分离`

