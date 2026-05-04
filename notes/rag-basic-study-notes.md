# 基础 RAG 原理：从文本切片到向量检索

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：RAG检索引擎核心，实现向量+BM25混合召回与语义匹配
> **简历价值**：体现信息检索、向量数据库（ChromaDB）、混合召回算法工程化能力

---

## 1. RAG 是什么

RAG（Retrieval-Augmented Generation，检索增强生成）是一种让 LLM 能够"查阅外部资料"的架构。核心思路：

```
用户提问 → 在知识库中检索相关文档 → 把检索结果拼入 prompt → LLM 基于资料回答
```

本文聚焦 RAG 的**检索**环节：如何把文档切碎、向量化、存入库、按语义相似度召回。

---

## 2. 文本切片（Text Chunking）

### 2.1 为什么要切片

- **长度限制**：嵌入模型（如 all-MiniLM-L6-v2）有最大输入长度（256 token），超长文本会被截断
- **检索精度**：整本书向量化 → 一个向量表示所有内容 → 无法定位到具体段落
- **语义纯净**：一个 chunk 应该只讲一件事，避免多个主题混在一起干扰向量匹配

### 2.2 固定窗口 + 重叠切片

本项目采用最经典的方法：

```
原始文本:  "RAG combines retrieval of relevant documents with LLM generation..."
           ├─────────── chunk_size=50 ───────────┤
chunk_1:   "RAG combines retrieval of relevant docu"
                  ├─────── overlap ───────┤
                         ├─────────── chunk_size=50 ───────────┤
chunk_2:                "relevant documents with LLM generation..."
```

```python
def _chunk_text(self, text: str) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + self.chunk_size
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        start += self.chunk_size - self.chunk_overlap  # 每次前进 chunk_size - overlap
    return chunks
```

### 2.3 参数选择

| 参数 | 本项目默认值 | 权衡 |
|------|-------------|------|
| `chunk_size` | 500 字符 | 太小 → 语义碎片化；太大 → 检索精度下降 |
| `chunk_overlap` | 50 字符 | 太小 → 边界信息丢失；太大 → 冗余存储 |

50 字符重叠确保：如果一个关键句正好落在 chunk_1 和 chunk_2 的边界上，chunk_2 的开头 50 字符会把它"兜住"。

---

## 3. 向量嵌入（Vector Embedding）

### 3.1 什么是向量嵌入

把一段文本映射成一个固定维度的浮点数数组（向量），使得**语义相似的文本 → 向量距离近**。

```
"Python is a programming language"  →  [0.12, -0.34, 0.78, ..., 0.05]  (384 维)
"Java is a programming language"    →  [0.11, -0.32, 0.79, ..., 0.04]  (方向接近)
"Bananas are yellow"                →  [-0.89, 0.45, -0.12, ..., 0.67]  (方向远离)
```

### 3.2 模型选择：all-MiniLM-L6-v2

| 特性 | 值 |
|------|-----|
| 架构 | MiniLM（轻量 Transformer） |
| 向量维度 | 384 |
| 最大输入 | 256 token |
| 模型大小 | ~87 MB |
| 速度 | CPU 上 ~100 句/秒 |
| 适用场景 | 英文语义相似度、轻量 RAG |

选择理由：**CPU 友好 + 离线运行 + 免费 + 足够好的英文语义理解**。比 OpenAI text-embedding-ada-002 免费，比 BERT-base 快 5 倍。

### 3.3 嵌入流程

```python
# ChromaDB 内部（调用 SentenceTransformer）
text = "PDF parsing extracts text..."
tokens = tokenizer(text)              # 分词 → [101, 2467, ...]
hidden = transformer(tokens)          # 12 层 Transformer → [384 维向量]
embedding = pooling(hidden)           # 池化 → 最终 384 维向量
```

---

## 4. ChromaDB 检索流程

### 4.1 架构总览

```
┌─────────────┐    add_documents()    ┌──────────────────────┐
│  Raw Text   │ ───────────────────→  │     ChromaDB         │
│  [str, str] │                       │  ┌────────────────┐  │
└─────────────┘    ① chunk (切片)      │  │  all-MiniLM    │  │
                         ↓             │  │  embedding     │  │
                    ② embed (向量化)   │  └───────┬────────┘  │
                         ↓             │          ↓           │
                    ③ store (持久化)   │  ┌───────────────┐   │
                                       │  │  HNSW Index   │   │
┌─────────────┐     search()          │  │ (近似最近邻)  │   │
│   Query     │ ───────────────────→  │  └───────┬───────┘   │
│   [str]     │                       └──────────┼───────────┘
└─────────────┘    ① embed query               │
                         ↓                      │
                    ② HNSW 索引检索 ←───────────┘
                         ↓
                    ③ Top-K 返回
```

### 4.2 ChromaDB 的定位

- **不是数据库**：不存业务数据，只存文本 + 向量 + metadata
- **不是搜索引擎**：不做倒排索引，做的是向量相似度（语义匹配，非关键词匹配）
- **是向量库**：专门存 embedding 并做高效 ANN（近似最近邻）检索

### 4.3 核心操作

```python
# 写入
collection.add(
    documents=["PDF parsing extracts text...", ...],  # 原文
    metadatas=[{"source": "notes.pdf", "chunk": 0}],  # 元数据
    ids=["doc_0_chunk_0"],                            # 唯一 ID
)  # ChromaDB 自动调用 embedding_function 向量化

# 查询
results = collection.query(
    query_texts=["How to parse PDF?"],  # 自动向量化
    n_results=5,                        # Top-5
)
# → {"ids": [[...]], "documents": [[...]], "distances": [[...]]}
```

---

## 5. Top-K 相似度：距离 vs 相似度

### 5.1 距离度量

ChromaDB 默认使用**余弦距离**（cosine distance）：

```
cosine_distance(A, B) = 1 - cos(A, B)
                       = 1 - (A · B) / (|A| × |B|)

取值范围：0（完全相同）到 2（完全相反）
```

**解读经验法则：**

| 距离范围 | 含义 |
|----------|------|
| 0.0 ~ 0.3 | 高度匹配，几乎同义 |
| 0.3 ~ 0.6 | 相近话题 |
| 0.6 ~ 0.9 | 松散关联 |
| 0.9 ~ 1.2 | 无关（但可能有共享词） |
| > 1.2 | 基本无关 |

### 5.3 为什么叫"Top-K"而非"精确匹配"

传统搜索（Elasticsearch / grep）是**关键词匹配**：搜"PDF"就只返回含"PDF"的文档。向量检索是**语义匹配**：搜"PDF text extraction"，即使文档中写的是"extracts text from PDF documents"（词序不同、表达不同），也能召回。

这就是 RAG 相比关键词搜索的核心优势。

---

## 6. 设计思路

BasicRAG 公开 API 仅 3 个方法 + 1 个 property，内部自增 ID 策略，通过 add_file() 组合 DocumentParser。

---

## 关键要点

1. **文本切片** = 固定窗口 + 重叠，解决嵌入模型长度限制和检索精度问题
2. **向量嵌入** = all-MiniLM-L6-v2 将 500 字符映射为 384 维向量，语义相似 → 向量相近
3. **ChromaDB** = 嵌入式向量库，HNSW 索引实现快速近似最近邻检索
4. **Top-K 相似度** = 余弦距离排序，距离越小越相关，范围 0（同义）~ 2（相反）
5. **完整链路** = DocumentParser → BasicRAG → ChromaDB，职责分离，接口极简

---

## RAG 检索来源溯源

### 问题背景

之前生成测试用例时，用户只能看到"AI 生成了 20 条用例"，但不知道 AI 参考了哪些知识片段。如果生成结果有误，用户无法追溯是因为"检索到的知识就是错的"还是"LLM 推理出错"。溯源功能就是给用户一个"看到 AI 参考了什么"的窗口。

### 类比：论文引用

```
写论文时，正文末尾要列出"参考文献"：
  [1] 张三. 软件测试方法. 2024.
  [2] 李四. 边界值分析实践. 2023.

溯源功能就是给 AI 生成的测试用例加上"参考文献"——
让用户看到每条知识片段来自哪个文档、第几个片段、语义距离多远。
```

### 数据流设计

```
add_documents() / add_file()
        │
        ▼
ChromaDB 存储: documents + metadatas (含 source + chunk_index)
        │
        ▼
search() 返回: {ids, documents, metadatas, distances}
        │
        ▼
Generator.generate() → self._last_search_results = results
        │
        ▼
generator.last_search_results (property)
        │
        ▼
st.session_state.search_meta → 前端 expander 展示
```

关键设计决策：**检索元数据随结果自然流动，不新建数据结构。** ChromaDB 的 `query()` 本身返回 metadatas，TwoLayerRAG 的 `_rebuild()` 和 `_trim()` 也天然保留 metadatas。只需要在 Generator 中"截获"一下检索结果并暴露给 UI。

### 踩坑预警

| 坑 | 症状 | 原因 | 解法 |
|----|------|------|------|
| **source 字段缺失** | 溯源面板显示"未知" | `add_documents()` 没传 metadatas | 在 `add_documents()` 中设默认值 `source="手动输入文本"` |
| **TwoLayerRAG 重排后 metadatas 丢失** | 溯源面板不显示或显示错误 | `_rebuild()` 没重建 metadatas | 已在 `_rebuild()`/`_trim()` 中处理，与 ids/documents 同步重建 |
| **rerun 后 search_meta 被清空** | 溯源面板消失 | session_state 没存检索结果 | 在 `st.rerun()` 前存到 `st.session_state.search_meta` |
| **大文档 chunk 太多** | 遍历所有 metadatas 很慢 | 通常只需要 top_k（5~20 条） | 检索只取 top_k 条，不遍历全库，性能无影响 |

---

## 双隔离向量库

### 问题背景

之前的 RAG 架构只有一个 ChromaDB collection，所有文档（PRD 规范、历史用例、参考文章……）混在一起。这带来两个问题：

1. **检索噪音**：用户搜「登录功能边界测试」，向量检索可能把\"密码长度至少8位\"（规范文档）和\"测试 5 位密码提示格式错误\"（历史用例）混排，无法区分来源类型
2. **无法定向召回**：某些场景下需要「只参考历史用例」或「优先参考规范文档」，单一 collection 做不到

双隔离向量库的解法：**用两个独立 collection 按内容类型隔离存储，检索时合并排序**。

### 类比：图书馆分区

```
单库架构 = 所有书堆在一个大仓库
  → 找"登录测试"相关的书时，技术规范和测试案例混在一起

双库架构 = 图书馆分两个阅览室
  ├── 规范阅览室（company_knowledge）→ PRD、需求文档、企业标准
  └── 案例阅览室（history_cases）→ 人工确认的优质历史用例

检索时：
  ① 两个阅览室各取 top_k 本相关的书
  ② 把两摞书按相关度合并排序
  ③ 取全局最相关的前 top_k 本
```

### 架构设计

```
add_documents(texts, doc_type="spec")
        │
        ├─ doc_type="spec" → company_knowledge collection
        └─ doc_type="case" → history_cases collection

search(query, top_k=5)
        │
        ├─ 向量检索 (VECTOR_WEIGHT=0.45) + BM25检索 (BM25_WEIGHT=0.55)
        ├─ RRF 融合两路排名
        ├─ LLM 重排精选 top_k 条
        ├─ 动态相似度阈值过滤
        │
        └─ 返回标准 ChromaDB 四件套 {ids, documents, metadatas, distances}
```

### 踩坑预警

| 坑 | 症状 | 原因 | 解法 |
|----|------|------|------|
| **一个库为空时合并排序出错** | `all_ids` 空列表导致空 zip | 只查了有数据的库 | 先判空：`if not all_ids: return {...空结构...}` |
| **collection 字段覆盖原 metadata** | 入库时的自定义字段丢失 | `meta["collection"] = doc_type` 覆盖同名键 | 使用内置字段名 `collection`，不与用户字段 `source` 冲突 |
| **count 总数不对** | 前端显示的 chunk 数翻倍 | 只计了一个 collection | 用 `sum(col.count() for ...)` 合计两个库 |
| **旧数据在旧 collection 中** | 重构后搜不到之前入库的文档 | 旧 collection 名是 "documents"，新的是 "company_knowledge" | 首次启动后重新上传文档即可（原型阶段可接受） |
| **base_id 跨库重复** | 两个库的 chunk ID 可能冲突 | 旧代码用全局 count 算 ID | 改为用目标 collection 的 `col.count()` 作为 base_id |

---

## 项目踩坑与复盘

### 踩坑1：RAG召回不全——「虚假交易」场景排查

用淘宝规则PDF测试「虚假交易的违规处理」时，RAG只召回了部分处罚场景，导致生成的用例遗漏了扣分、降权等核心处罚措施。

**排查过程：**
1. 先检查向量检索的Top-5结果——发现只命中了"虚假交易定义"和"一般处罚"，缺失"严重情节""扣分细则""降权规则"等片段
2. 检查BM25索引——发现BM25索引已构建但RRF权重偏向语义（VECTOR_WEIGHT=0.6），对"扣分""降权"等精确关键词匹配不够
3. 检查拆分逻辑——需求仅12字符，远低于200字符的拆分阈值，复杂规则场景未触发子问题拆分

**解决措施：**
- 将BM25_WEIGHT从0.4提升至0.55，确保关键词匹配优先
- 将DECOMPOSE_MIN_CHARS从200降至80，让短但语义密集的查询也能触发拆分
- 将RAG_TOP_K从5提升至15，保证多维度处罚规则全部覆盖
- 新增LLM辅助拆分：当机械拆分失效时，由DeepSeek分析需求并拆分为子问题

**教训：** RAG参数不能一套默认值走天下。规则/法律类文档依赖精确关键词匹配，需要调高BM25权重；复杂主题即使查询很短也要拆分检索。

### 踩坑2：删除功能的三层匹配策略

实现`delete_document()`时，最初只按ChromaDB原始ID删除。测试时发现上层传入的是doc_id（如"doc_3"），而不是ChromaDB的chunk_id（如"doc_3_chunk_0"），导致删除失败。

**解决过程：**
- 策略1：按metadata.doc_id精确匹配 → 覆盖doc_id场景
- 策略2：按ChromaDB原始ID匹配 → 兼容直接传入chunk_id
- 策略3：按metadata.source模糊匹配 → 兜底按文件名删除

三层递进，命中即删，均未命中则warn日志。加日志后逐层验证，确认三层策略覆盖了所有调用方场景。

### 踩坑3：ChromaDB Windows文件锁定

在Windows上运行ChromaDB时，进程退出后`chroma_db/`目录下的部分文件仍被锁定，导致下次启动时`PersistentClient`报错。

**解决：** 确认是ChromaDB的sqlite3连接未正常关闭导致。在`__init__`中增加异常时`_client.reset()`调用，同时使用`tempfile.TemporaryDirectory(ignore_cleanup_errors=True)`处理临时目录残留。

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 实现向量+BM25混合召回+RRF融合，调优权重后规则文档检索命中率显著提升 |
| 2 | 设计三层匹配删除策略（doc_id → chunk_id → source），覆盖所有调用场景 |
| 3 | 编写LLM辅助查询拆分逻辑，将复杂需求的检索覆盖率提升 |
| 4 | 实现动态相似度阈值过滤，根据候选池大小自适应调整过滤严格度 |
| 5 | 解决ChromaDB在Windows下的文件锁定问题，保障持久化存储可靠性 |

**技术栈标签：** `ChromaDB` · `BM25` · `RRF融合` · `SentenceTransformers` · `混合检索` · `向量数据库`



