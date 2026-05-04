# PRD Test Agent — 新对话启动包

> **项目定位：** 一个基于 RAG + LLM 的测试用例自动生成 Agent——输入自然语言需求，自动检索知识、生成结构化用例、五维评审打分、人工确认归档形成自学习闭环，最终可导出 5 种格式。用 Python 模块化从零搭建，适合放入简历作品集。

---

## 1. 我的身份与任务

- **身份：** 大三学生，正在做毕业/简历项目
- **工具：** Claude Code（终端内 AI 编程助手）
- **工作方式：** 边学边写——每个模块写完立即生成学习笔记
- **项目周期：** 模块化迭代，核心功能已全部完成

---

## 2. 项目概况

| 项目 | 详情 |
|------|------|
| **路径** | `e:\学\实习\prd-test-agent` |
| **Python** | 3.13.1 |
| **虚拟环境** | `venv\Scripts\activate`（Windows） |
| **LLM** | DeepSeek V4 Pro（OpenAI 兼容接口） |
| **嵌入模型** | all-MiniLM-L6-v2（384 维 SentenceTransformer） |
| **向量库** | ChromaDB（HNSW，双 collection 隔离） |
| **UI** | Streamlit（深色主题，双栏人机共创模式） |
| **依赖** | chromadb, sentence-transformers, openai, python-dotenv, pdfplumber, python-docx, streamlit, pandas, openpyxl, pyyaml |

**启动命令：**
```bash
cd e:\学\实习\prd-test-agent
venv\Scripts\activate
set HF_ENDPOINT=https://hf-mirror.com
streamlit run ui/streamlit_app.py
```

---

## 3. 当前项目结构

```
prd-test-agent/
├── .env                              # LLM API 配置（DeepSeek）
├── .env.example                      # 配置模板
├── .gitignore                        # 忽略 .env / venv / chroma_db
├── requirements.txt                  # 完整依赖（10 项）
├── STARTER_PACK.md                   # 本文件
│
├── config/                           # 配置中心（新增）
│   ├── __init__.py
│   ├── prompts.py              ✅    # PromptManager：统一 Prompt 模板管理（159行）
│   └── settings.py             ✅    # 16 项配置集中管理，三级优先级（55行）
│
├── core/                             # 核心引擎
│   ├── __init__.py
│   ├── llm_api.py              ✅    # LLM API 封装 + 重试（79行）
│   ├── parser.py               ✅    # PDF/DOCX 文档解析（79行）
│   ├── rag_basic.py            ✅    # 双隔离向量库 RAG：切片→双库检索→合并排序（157行）
│   ├── generator.py            ✅    # 测试用例生成器（135行）
│   ├── two_layer_rag.py        ✅    # 两层漏斗 RAG（继承 BasicRAG）（134行）
│   └── critic_agent.py         ✅    # 对抗评审：五维评分 1-10 + golden_case（168行）
│
├── ui/                               # Streamlit 前端
│   ├── __init__.py
│   ├── components.py           ✅    # 可复用 UI 组件库（293行）
│   └── streamlit_app.py        ✅    # 双栏人机共创主控（424行）
│
├── .streamlit/
│   └── config.toml                   # 深色主题 + 50MB 上传
│
├── notes/                            # 学习笔记（9 个 .md，2475 行）
│   ├── project-skeleton-study-notes.md
│   ├── llm-api-study-notes.md
│   ├── parser-study-notes.md
│   ├── rag-basic-study-notes.md
│   ├── generator-study-notes.md
│   ├── two-layer-rag-study-notes.md
│   ├── critic-agent-study-notes.md
│   ├── streamlit-ui-study-notes.md
│   └── _temp/知识库回流-开发日志.md
│
└── chroma_db/                        # ChromaDB 持久化（运行时生成）
```

- **总代码量：** 1683 行（config 214 + core 752 + ui 717）
- **学习笔记：** 9 个文件，2475 行

---

## 4. 已完成模块详解

### 配置层

| 模块 | 核心类/函数 | 功能 | 行数 |
|------|-----------|------|------|
| `config/settings.py` | 16 个配置常量 | 环境变量→.env→默认值三级优先级，集中管理 | 55 |
| `config/prompts.py` | `PromptManager` | 所有 LLM Prompt 模板 + `str.format(**kwargs)` 动态注入 | 159 |

### 核心引擎

| 模块 | 核心类/函数 | 功能 | 行数 |
|------|-----------|------|------|
| `core/llm_api` | `chat(messages, temperature)` | OpenAI-compatible API 封装，内置重试+单例缓存 | 79 |
| `core/parser` | `DocumentParser` | PDF（pdfplumber）/ DOCX（python-docx）→ 纯文本 | 79 |
| `core/rag_basic` | `BasicRAG` | 双隔离向量库（company_knowledge/history_cases），双库检索合并排序，confirmed 用例 ×0.95 加权 | 157 |
| `core/generator` | `TestCaseGenerator` | 6 步流水线：RAG 检索→拼接上下文→Prompt 模板→LLM→JSON 解析→重试，暴露 `last_search_results` 供溯源 | 135 |
| `core/two_layer_rag` | `TwoLayerRAG(BasicRAG)` | 继承 BasicRAG，重写 search()：粗筛 top-20 → LLM 重排 → 返回 top_k | 134 |
| `core/critic_agent` | `CriticAgent` | 五维评分 1-10（覆盖/逻辑/去重/规范/参考）+ golden_case 对比评审 + 兜底降级 | 168 |

### UI 层

| 模块 | 核心函数 | 功能 | 行数 |
|------|---------|------|------|
| `ui/components.py` | 10 个渲染函数 | 用例表格、导出按钮组、五维评审报告、溯源面板、聊天历史、思维链等 | 293 |
| `ui/streamlit_app.py` | `main()` | 双栏人机共创：左栏需求+聊天微调+思维链，右栏表格+导出+评审+归档 | 424 |

### 模块依赖关系

```
config/  ←── 所有模块统一依赖
    ├── prompts.py (PromptManager)
    └── settings.py (16 配置项)

core/
    llm_api.py  ←── parser.py（独立）
        ↑
        ├── rag_basic.py  ←── 双库隔离 + 加权检索
        │       ↑
        │       └── two_layer_rag.py  ←── 继承 rag_basic，加 LLM 重排
        │
        ├── generator.py  ←── rag_basic + llm_api + PromptManager
        │
        └── critic_agent.py  ←── llm_api + PromptManager

ui/
    components.py  ←── 纯渲染函数，参数化
    streamlit_app.py  ←── 整合以上全部 + components
```

---

## 5. 关键环境信息

| 配置项 | 当前值 | 说明 |
|--------|--------|------|
| `LLM_API_KEY` | `sk-2d336...` | DeepSeek API Key |
| `LLM_BASE_URL` | `https://api.deepseek.com` | DeepSeek 接口 |
| `LLM_MODEL` | `deepseek-v4-pro` | 当前模型 |
| `HF_ENDPOINT` | `https://hf-mirror.com` | HuggingFace 国内镜像（必须设） |
| Python | 3.13.1 | |
| 虚拟环境 | `e:\学\实习\prd-test-agent\venv` | 含全部依赖 |
| 平台 | Windows 11 | 注意路径反斜杠 |
| Shell | Git Bash（bash 语法） | 中文路径偶有乱码不影响功能 |

---

## 6. 踩过的坑与解决方案

| 坑 | 症状 | 解决方案 |
|----|------|----------|
| **Windows 中文路径乱码** | bash 终端中文显示为乱码 | 不影响程序运行，看重数字和英文字段 |
| **ChromaDB 文件锁定** | `tempfile.TemporaryDirectory` 清理报 PermissionError | 加 `ignore_cleanup_errors=True` |
| **SentenceTransformer 下载慢** | 首次运行卡在 Loading weights | `set HF_ENDPOINT=https://hf-mirror.com` |
| **LLM 返回非纯 JSON** | `json.loads` 报错 | 正则提取 \`\`\`json ... \`\`\` + 重试 + 兜底 |
| **Git Bash 不认 `source`** | `source venv/bin/activate` 报错 | Windows 用 `venv\Scripts\activate` |
| **CSV 中文 Excel 乱码** | Excel 打开 CSV 全乱码 | 文件头写入 UTF-8 BOM `﻿` |
| **YAML 中文转义** | `!!python/str` 污染输出 | `yaml.dump(allow_unicode=True)` |
| **Streamlit 每次 rerun 重建 ChromaDB** | 模型重复加载 | `session_state` 缓存 RAG 实例，按模式 key 存储 |
| **`streamlit_app.py` 模块导入失败** | `ModuleNotFoundError: streamlit` | 用 venv python 运行，不用系统 python |
| **critic prompt JSON 花括号** | `str.format()` 报 KeyError | 字面花括号 `{{` / `}}` 双写转义 |

---

## 7. 持续规则提醒（开发铁律）

1. **写完代码即刻生成学习笔记** → `notes/xxx-study-notes.md`，用生活场景类比解释技术概念
2. **所有配置从 `.env` 读取，不硬编码** → 通过 `config/settings.py` 统一入口
3. **所有 Prompt 存入 `config/prompts.py`** → 通过 `PromptManager.get_messages()` 获取
4. **每个模块含 `if __name__ == "__main__"` 自测**
5. **core 模块 ≤180 行，简洁优先**
6. **兜底策略必须有：** LLM/解析失败不崩溃，降级返回可用结果
7. **开闭原则：** 修 bug 只改一处，加功能扩展现有代码
8. **增量更新：** 不破坏已有功能，generator / RAG / critic / archive 各自独立
9. **笔记风格：** 大白话类比 + 代码拆解 + 坑点预警 + 简历亮点话术
10. **中文注释，英文接口名**

---

## 8. 已实现的核心功能特性

| 特性 | 说明 |
|------|------|
| 双隔离向量库 | company_knowledge（规范）+ history_cases（历史用例），双库检索合并排序 |
| 两层漏斗检索 | 向量粗筛 top-20 + LLM 精排 → top_k，带兜底降级 |
| 检索来源溯源 | 每条知识片段标注 source + chunk_index + collection + 距离，UI 折叠面板展示 |
| 已确认用例加权 | history_cases 中 confirmed=True 的片段距离 ×0.95，排名优先 |
| 五维评审评分 | 覆盖度/逻辑/去重/规范/参考（1-10），golden_case 对比评审 |
| 知识库自学习闭环 | 人工确认 → 归档 history_cases → 搜索加权 → 下次生成更准 |
| 多格式导出 | Excel / CSV / JSON / YAML / Markdown 五格式一键下载 |
| 聊天微调指令 | 关键词检测（增加/删除/修改/合并/优先级）→ 拼接需求重新生成 |
| 思维链展示 | 展示 AI 分析过程摘要 |
| 配置集中管理 | 16 项参数三级优先级，PromptManager 模板化 |

---

## 9. 下一步迭代任务

| 优先级 | 任务 | 说明 |
|--------|------|------|
| P1 | **pytest 单元测试** | 为每个 core 模块写 pytest（mock LLM 调用） |
| P1 | **批量文档导入** | 支持整个文件夹 PDF/DOCX 一键导入 |
| P2 | **用例历史管理** | 保存每次生成+评审记录，支持回溯对比 |
| P2 | **更多输出格式** | 支持 XMind 思维导图、Word 导出 |
| P3 | **部署上线** | Streamlit Cloud / HuggingFace Spaces |
| P3 | **多语言需求支持** | 扩展英文/日文需求输入 |

---

> **下次新窗口开始时，复制粘贴本文全文或核心部分，即可从此处无缝继续。**
