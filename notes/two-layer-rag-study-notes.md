# TwoLayerRAG：两层漏斗检索原理与实现

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：双层RAG精排引擎，向量粗筛+LLM精排提升检索精度
> **简历价值**：体现继承设计模式、降级兜底策略、检索优化能力

---

## 1. 什么是两层漏斗？（类比：图书馆管理员 + 精读助手）

```
用户问："如何测试登录功能？"

第一层（向量粗筛）—— 图书馆管理员
  从 10000 本书中快速捞出 20 本看起来相关的
  特点：速度快（毫秒级），但判断粗糙（只看书名和目录）

第二层（LLM 精排）—— 精读助手
  翻开这 20 本书逐本阅读，挑出最贴切的 5 本
  特点：准确但慢（秒级），LLM 逐条对比语义
```

**漏斗效应：** 10000 → 20（向量筛）→ 5（LLM 排），层层缩小，用快方法过滤掉 99.8% 的无关内容，再用慢方法精挑。

## 2. 向量检索和 LLM 重排各自擅长什么？

| 维度 | 向量检索（BasicRAG） | LLM 重排（TwoLayerRAG） |
|------|---------------------|------------------------|
| **原理** | 余弦相似度计算向量距离 | 逐条阅读理解语义匹配 |
| **速度** | 毫秒级（HNSW 索引） | 秒级（LLM 推理） |
| **规模** | 可处理百万级文档 | 仅适合 20~50 条候选 |
| **准确度** | 中等（只匹配"形似"） | 高（理解"神似"） |
| **能理解** | 关键词共现、主题相似 | 隐含意图、逻辑关系、反义词区分 |
| **典型错误** | "不能登录"和"如何登录"距离很近（都含"登录"） | 基本不会犯这类错误 |

### 一个典型案例

查询："登录时密码输错3次后的处理流程"

- **向量检索**可能把"密码输错3次"和"密码长度至少8位"排到相近位置，因为它们都含"密码"+"数字"
- **LLM 重排**能区分：前者是**异常流程**（错误锁定），后者是**规则校验**（格式要求），语义完全不同

这就是为什么需要两层：向量负责**召回**（宁可多召回不可漏），LLM 负责**精确**（从召回中挑出真正相关的）。

## 3. 为什么用继承而不是重写一个全新类？

### 开闭原则（Open-Closed Principle）

> 对扩展开放，对修改封闭。

```python
class TwoLayerRAG(BasicRAG):  # 只重写 search()
    def search(self, query, top_k=5):
        ...
```

优势：

1. **上层无感知** — `TestCaseGenerator` 不关心你用的是 BasicRAG 还是 TwoLayerRAG，它只管调 `.search()`
2. **零重复代码** — `add_documents()`、`add_file()`、`_chunk_text()`、`count` 全部复用父类
3. **可插拔** — 一行代码切换单层/双层：

```python
# 单层
rag = BasicRAG()

# 双层——其他代码不用改
rag = TwoLayerRAG()

generator = TestCaseGenerator(rag)  # 不管是哪种 RAG，接口一样
```

### 如果不用继承会怎样？

- 要把 `add_documents`、`add_file`、`_chunk_text` 全部复制一遍
- 父类修了 bug，TwoLayerRAG 不会自动继承修复
- 代码膨胀 3 倍以上

## 4. 关键代码拆解：search() 的 4 个阶段

### 阶段① 向量粗筛

```python
COARSE = 20
coarse = super().search(query, top_k=COARSE)
docs = coarse.get("documents", [[]])[0]
```

- `super().search()` 调父类的 ChromaDB 向量检索
- 取 20 条而非最终的 5 条——宁可多不可漏
- 为什么是 20？经验值：20~50 之间，太少精排空间不够，太多 LLM 推理慢且贵

### 阶段② 候选跳过判断

```python
if len(docs) <= top_k:
    return coarse  # 不用重排了
```

知识库总共不到 5 条文档时，跳过 LLM 调用，直接返回。省钱省时。

### 阶段③ LLM 重排

```python
reply = chat(self._build_rerank_messages(query, docs, top_k), temperature=0.0)
indices = self._parse_indices(reply, len(docs), top_k)
```

Prompt 设计要点：
- temperature=0.0（完全确定性——格式要求严格，零发散）
- 候选文档截断到 200 字（LLM 上下文有限，全文会爆 token）
- 格式要求极度明确："只返回 JSON 数组，例如 [3, 0, 15, 7, 12]"

### 阶段④ 重建结果 + 兜底

```python
return self._rebuild(coarse, indices)
# 或
return self._trim(coarse, top_k)  # LLM 失败时
```

`_rebuild` 按 LLM 排好的索引顺序重建 `{ids, documents, metadatas, distances}` 四件套，格式与父类完全一致。

`_trim` 是救命稻草——直接取粗筛前 N 条，虽不精确但保证系统可用。

## 5. 坑点预警

### 坑1：LLM 返回的不是纯 JSON 数组

**症状：** `"经过分析，最相关的3条文档索引为：[0, 2, 1]"`

**对策：**
- Prompt 中用"不要加任何解释"反复强调
- temperature=0.0 减少发散
- `_parse_indices` 中先处理 ```json``` 包裹，再用 json.loads

### 坑2：LLM 返回的索引越界

**症状：** 只有 20 条候选，LLM 却返回了 `[25, 3, 7]`

**对策：** `_parse_indices` 中逐条校验 `0 <= i < n_docs`，越界直接抛异常触发兜底

### 坑3：LLM 返回的索引数量不够

**症状：** 要 top_k=5，LLM 只返回了 `[3, 0]`

**对策：** `return indices[:top_k]`（不强制要求数量匹配，有多少用多少）

### 坑4：LLM 调用超时或网络错误

**症状：** API 超时、429 限流

**对策：** 整个重排逻辑包裹在 `try/except Exception` 中，任何异常都触发 `_trim` 兜底，保证调用方不会因重排失败而崩溃

### 坑5：粗筛结果本身就不相关

**症状：** 知识库里没有相关内容，向量检索的 top-20 全是"伪相关"

**对策：** 这个问题不在 TwoLayerRAG 层面解决——应该在入库阶段提高文档质量和 embedding 模型精度

## 6. 项目整体视角

###  两层漏斗在整个流水线中的位置

```
需求文本
  │
  ├──→ TwoLayerRAG.search()
  │       ├── ① BasicRAG.search(top_k=20)  ← 向量粗筛
  │       └── ② LLM 重排 → top_k=5
  │
  ├──→ TestCaseGenerator.generate()
  │       └── 拼接参考上下文 → LLM 生成用例
  │
  └──→ 输出：list[dict] 结构化测试用例
```

### 扩展方向

1. **Cross-encoder 重排模型**（如 bge-reranker-v2-m3）：比 LLM 更快更便宜，适合高吞吐场景
2. **多路召回融合**：向量检索 + BM25 关键词检索 → 合并去重 → LLM 精排
3. **动态 COARSE 值**：根据知识库大小自动调整粗筛数量

---

## 项目踩坑与复盘

### 踩坑1：LLM重排的索引越界

LLM重排返回索引 `[25, 3, 7]` 但候选只有20条文档，访问`docs[25]`导致IndexError。

**解决：** 在`_parse_indices()`中逐条校验`0 <= i < n_docs`，越界索引自动过滤。同时添加兜底trim逻辑——任何重排阶段异常都回退到取粗筛前N条，保证系统不崩溃。

### 踩坑2：LLM重排的API调用超时

TwoLayerRAG的重排阶段调用LLM，当DeepSeek API响应慢时，整个检索流水线被阻塞。

**解决：** 重排逻辑包裹在`try/except Exception`中，任何LLM调用异常都触发`_trim()`兜底——直接取向量粗筛的前top_k条返回。虽不精确但保证可用。

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 设计两层漏斗RAG架构（向量粗筛→LLM精排），在检索速度与精度间取得平衡 |
| 2 | 采用继承设计模式（重写search()方法），实现单层/双层检索零代码切换 |
| 3 | 实现降级兜底策略：LLM重排失败时自动回退粗筛结果，保证系统鲁棒性 |
| 4 | 设计候选跳过优化：候选数不足时直接跳过LLM调用，节省API开销 |

**技术栈标签：** `两层漏斗` · `LLM Reranker` · `继承设计` · `降级兜底` · `RAG优化`
