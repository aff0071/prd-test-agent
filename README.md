# PRD Test Agent

![Python](https://img.shields.io/badge/Python-3.10-green)
![Streamlit](https://img.shields.io/badge/Framework-Streamlit-red)
![LLM](https://img.shields.io/badge/LLM-DeepSeek%20V4-blue)
![VectorDB](https://img.shields.io/badge/VectorDB-ChromaDB-orange)

> **"从精准检索到智能共创，重塑测试用例生成体验。"**

PRD Test Agent 是一款基于 **RAG + LLM** 的智能测试用例生成工具。它采用 **BM25+向量混合检索 + LLM 重排 + 对抗评审** 闭环设计，解决传统 AI 工具"幻觉严重""经验难复用""流程割裂"的痛点，具备事实核查与自动补充召回的可靠生成能力。

---

## 一、项目背景与定位

### 1.1 行业痛点

在软件测试领域，测试人员长期面临以下挑战：

*   **文档理解耗时**：PRD（需求文档）冗长，人工提取测试点效率低，规则类文档（如淘宝违规处罚标准）动辄数十页，逐条对照编写用例极其耗时。
*   **用例覆盖不全**：容易遗漏边界值、异常场景或多档处罚标准（轻微/一般/严重），人工很难穷举所有规则组合。
*   **经验难以复用**：优质历史用例沉淀在文档坟墓中，新人无法自动联想"类似需求以前怎么测的"。
*   **AI 生成幻觉**：通用大模型不懂企业内部规范（如密码长度策略、退款时效规则），生成内容"假大空"，关键数值凭空编造。

### 1.2 产品定位

构建 **"精准检索 → 智能共创 → 对抗评估"** 的完整闭环体系：

*   **精准检索**：BM25 关键词 + 向量语义双路召回 + RRF 融合 + LLM 重排，像"考古"一样从知识库中挖掘规则原文。
*   **智能共创**：双栏人机交互 + 聊天微调 + 复杂需求自动拆分检索，支持持续迭代优化。
*   **对抗评估**：AI Critic 多维度评审 + 事实核查 + 补充召回自动重生成，像 QA 专家一样对用例进行质检。

---

## 二、核心功能亮点

### 功能一：漏斗式 RAG 精准检索体系

> **解决痛点**：解决通用大模型不懂业务规范、检索噪音多、幻觉严重的问题。

*   **输入**：非结构化资产（PDF / DOCX / 手动输入文本）+ 当前需求描述。
*   **处理 (The Funnel)**：
    1.  **文本切片 (Smart Chunking)**：500 字符固定窗口 + 50 字符重叠，保证语义片段不被截断。
    2.  **双路混合召回 (Hybrid Recall)**：BM25 关键词检索（精确匹配规则术语如"扣分""降权"）+ 向量语义检索（语义匹配同义表达），两路并行。
    3.  **RRF 加权融合 (Reciprocal Rank Fusion)**：两路排名按权重融合，可动态调整关键词/语义偏向。
    4.  **LLM 智能重排 (LLM Rerank)**：DeepSeek V4 对候选片段按"是否包含具体规则/处罚标准/申诉条件"排序，优先保留核心干货。
    5.  **动态阈值过滤 + 复杂需求自动拆分**：自适应阈值剔除低相关片段；超长需求自动拆分为子问题分别检索，覆盖多主题。
*   **输出**：高纯度核心知识上下文，向用户**透明展示**引用来源文件名 + 所属知识库（企业规范/历史用例）+ 相似度分。

### 功能二：双栏智能共创体系

> **解决痛点**：交互体验差、无法微调、生成结果不可溯源。

*   **输入**：多模态材料（PDF / DOCX 文件 + 手动输入文本 + 聊天补充指令）。
*   **处理**：
    1.  **双栏人机共创交互**：
        *   *左侧（需求输入 + 思维链）*：展示 RAG 检索结果、AI 分析思路、知识片段来源溯源，支持多轮聊天微调（"补充一条异常场景""把优先级改成 P0"）。
        *   *右侧（实时交付 + 评估）*：动态渲染结构化表格，支持单元格直接编辑、优先级/模块修改、单条归档。
    2.  **强约束 Prompt 工程**：六条核心铁律（严禁编造 / 必须引用来源 / 宁缺毋滥 / 数值精确复制 / 禁止臆造规范 / 不确定就说不确定）写入 system prompt，杜绝幻觉。
    3.  **事实核查 + 补充召回闭环**：生成后自动调用 AI 核查每条用例的关键断言是否能在知识库中找到原文支撑。若发现 `fail`，自动提取失败场景补充检索、重新生成。
*   **输出**：
    *   支持 **Excel / CSV / JSON / YAML / Markdown** 五种格式一键导出。
    *   **资产回流**：确认后的优质用例可"归档"回知识库，加权提升后续检索排名，形成自学习闭环。

### 功能三：智能对抗评估体系

> **解决痛点**：人工验收慢、缺乏标准度量、幻觉难以发现。

*   **输入**：生成的测试用例 + 原始需求 + 可选的标准/黄金用例 (Golden Case)。
*   **处理**：
    1.  **独立评审 Agent (AI Critic)**：构建"QA 验收专家"角色，与生成者形成对抗。
    2.  **多维质检**：覆盖度分析 / 逻辑自洽性检查 / 去重检测 / 规范合规性 / 标准用例参考度（五维 1-10 分）。
    3.  **差异化比对**：若上传了标准用例 (Golden Case)，自动计算与标准用例的覆盖偏差；未上传则自动隐藏该维度。
*   **输出**：可视化**质量评估报告**（综合评分 + 五维进度条 + 问题列表按严重程度分色 + 改进建议），"发现问题"和"改进建议"默认折叠，面板限高 550px 滚动。

---

## Demo 展示

### 知识库管理 + 文件上传 + 文档解析

![知识库管理](1.png)
*图 1：知识库管理界面 — 查看已上传文档、切片数、来源*

![文件上传与解析](2.png)
*图 2：上传 PDF 规范文档，自动解析文本并切片入库*

![文档列表](3.png)
*图 3：双库隔离展示 — 企业规范库与历史用例库独立管理*

### RAG 检索 + 测试用例生成

![RAG检索溯源](4.png)
*图 4：检索来源溯源面板 — 展示知识片段来源、相似度、所属知识库*

![测试用例生成](5.png)
*图 5：双栏共创主界面 — 左栏思维链 + 聊天微调，右栏表格编辑 + 导出*

### 评审评估 + 导出 + 归档

![AI评审报告](6.png)
*图 6：AI 智能评估 — 五维评分 + 问题列表 + 改进建议*

![导出与归档](7.png)
*图 7：多格式导出 + 用例确认归档，形成自学习闭环*

---

## 三、技术栈与架构

### 3.1 核心技术栈

| 模块 | 技术选型 | 理由 |
| :--- | :--- | :--- |
| **Lang** | **Python 3.10** | AI 领域标准语言，生态最丰富。 |
| **Frontend** | **Streamlit** | 专为数据科学设计，支持 `Session State` 状态管理与快速迭代。 |
| **LLM** | **DeepSeek V4 Pro** | OpenAI 兼容接口，可无缝切换 GPT / 本地模型。 |
| **Embedding** | **all-MiniLM-L6-v2** | 384 维轻量 Transformer，离线可用，无需 GPU。 |
| **Vector DB** | **ChromaDB** | 轻量级本地向量数据库，零配置、持久化、保障数据隐私。 |
| **Doc Parser** | **pdfplumber + python-docx** | PDF 坐标聚类重建文本，DOCX 直接遍历 OOXML 树。 |
| **Export** | **openpyxl + pyyaml + pandas** | 五格式导出，CSV 带 BOM 头解决 Windows Excel 中文乱码。 |

### 3.2 核心代码模块说明

本项目采用模块化分层架构：`config/`（配置层）→ `core/`（核心逻辑层）→ `ui/`（前端交互层）。

#### 配置层 (`config/`)

*   **`settings.py`**：全局配置中心，16 个超参通过环境变量 → .env → 默认值三级优先级管理，所有模块统一从这里读取参数。
*   **`prompts.py`**：`PromptManager` 统一模板管理器。Generator / Critic / Rerank / FactCheck 四组 Prompt 全部模板化，基于 `str.format(**kwargs)` 动态注入参数，实现"指令"与"业务逻辑"的解耦。

#### 核心逻辑层 (`core/`)

*   **`parser.py` (文档解析引擎)**：策略模式统一 `parse()` 接口，自动适配 PDF / DOCX 两种格式，具备延迟导入、三级异常处理。
*   **`rag_basic.py` (RAG 检索引擎)**：双隔离向量库 + BM25 关键词检索器 + RRF 混合融合 + LLM 重排 + 动态阈值 + 自动拆分，完整的混合检索流水线。
*   **`two_layer_rag.py` (两层漏斗 RAG)**：继承 BasicRAG，重写 search() 实现向量粗筛 → LLM 精排，自动降级兜底。
*   **`generator.py` (测试用例生成器)**：6 步流水线（RAG 检索 → 拼接上下文 → Prompt 模板 → LLM 调用 → JSON 解析 → 重试兜底）+ 事实核查 + 补充召回自动重生成。
*   **`critic_agent.py` (对抗评审 Agent)**：五维量化评分（覆盖/逻辑/去重/规范/参考），结构化问题报告，支持 Golden Case 差异化比对。
*   **`llm_api.py` (LLM 统一网关)**：OpenAI 兼容接口封装，`@lru_cache` 单例 client，内置自动重试 + 线性退避，换模型只需改 `.env`。

#### 前端交互层 (`ui/`)

*   **`main.py` (主控台)**：双栏布局流程编排。左栏需求输入 + 聊天微调 + 思维链展示，右栏表格编辑 + 导出 + 评审 + 归档。
*   **`components.py` (UI 组件库)**：表格渲染与编辑、多格式导出、评审报告渲染、溯源面板折叠展示。
*   **`sidebar.py`**：API Key 配置 + RAG 模式（Basic / TwoLayer）动态切换。

---

## 四、未来展望

1.  **输入端拓展**：
    *   集成 **FastAPI**，支持飞书/钉钉机器人接入，实现 IM 群组中的"对话即测试"。
    *   增加 URL 解析能力（直接读取在线 PRD / Jira / Confluence 文档）。
    *   支持 UI 设计图上传，利用多模态模型识别界面元素并推导交互逻辑。
2.  **输出端 Agent 化**：
    *   自动化脚本生成：利用生成的结构化数据，调用大模型生成 **Pytest / Midscene.js** 执行脚本。
    *   集成 CI/CD 流水线，实现"从 PRD 到可执行测试脚本"的自动化闭环。
3.  **上游 PRD 质检**：
    *   增加 **"PRD 逻辑漏洞分析"** 模块，在生成用例前先对需求文档本身进行完整性、一致性检查（如条件冲突、遗漏分支、未定义术语）。

---

## 安装与运行

本项目提供 **Docker（推荐）** 和 **本地源码** 两种部署方式。

### 方式一：Docker 部署（推荐）

```bash
# 1. 克隆项目
git clone <your-repo-url>
cd prd-test-agent

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 LLM_API_KEY

# 3. 一键启动
docker-compose up -d --build
```

启动后访问 http://localhost:8501

> **数据持久化**：Docker 已配置挂载卷，知识库（向量数据）保存在本地 `chroma_db/` 目录，重启容器数据不会丢失。

### 方式二：本地源码部署（开发调试）

```bash
# 1. 创建虚拟环境
python -m venv venv

# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 LLM_API_KEY

# 4. 启动应用
# Windows: 设置 HuggingFace 国内镜像（首次启动需下载嵌入模型）
set HF_ENDPOINT=https://hf-mirror.com

streamlit run ui/streamlit_app.py
```

访问 http://localhost:8501

### 模块自测

每个 `core/` 模块均含 `if __name__ == "__main__"` 自测代码：

```bash
python -m core.parser
python -m core.rag_basic
python -m core.generator
python -m core.critic_agent
```

### 环境变量参考

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `LLM_API_KEY` | — | DeepSeek / OpenAI API Key |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | API 端点（可切换为 DeepSeek / vLLM） |
| `LLM_MODEL` | `deepseek-v4-pro` | 模型名 |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | 嵌入模型 |
| `RAG_TOP_K` | `15` | 检索返回片段数 |
| `GENERATOR_TEMPERATURE` | `0.1` | 生成温度（低温保证格式稳定） |

---

## License

MIT
