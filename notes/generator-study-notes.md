# TestCaseGenerator：把 RAG + LLM 组装成自动化出卷机

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：测试用例生成流水线，串联RAG检索与LLM生成
> **简历价值**：体现Prompt Engineering、LLM应用开发、流水线设计能力

---

## 1. 模块做了什么？（类比：课代表出卷子）

```
老师（你）说："请出 5 道关于登录功能的考题"
课代表（Generator）：
  ① 去课本（RAG 向量库）里翻"登录"相关章节
  ② 把找到的段落整理成参考资料
  ③ 递给出卷老师（LLM）说"请按这个格式出卷"
  ④ 老师交卷，课代表检查格式是否合规
  ⑤ 格式不对就让老师重出一遍
  ⑥ 交出最终考卷（list[dict]）
```

**一句话：** 把"需求 → 检索 → Prompt → LLM → JSON 解析"串成一条完整的自动化流水线。

---

## 2. 用了哪些技术？

### 2.1 RAG（Retrieval-Augmented Generation）

- `BasicRAG.search(requirement_text, top_k=RAG_TOP_K)` 用语义相似度从向量库中检索最相关的知识片段
- 检索结果作为"参考资料"注入 prompt，让 LLM 生成的用例有据可依
- 不做关键词匹配，而是做语义匹配——搜"登录"也能召回"密码"相关片段

### 2.2 Prompt Engineering（提示词工程）

本模块的 prompt 设计拆解：

| 组件 | 内容 | 目的 |
|------|------|------|
| **角色设定** | "你是一名资深测试工程师..." | 锁定 LLM 回答风格 |
| **任务说明** | "阅读需求文本和参考知识，生成高覆盖率用例..." | 明确 TODO |
| **原始需求** | `{requirement_text}` | 输入数据 |
| **参考上下文** | `【参考知识1】...` | 注入外部知识 |
| **输出格式** | "只返回一个 JSON 数组..." | 限定输出结构 |
| **优先级定义** | P0/P1/P2 的具体含义 | 消除歧义 |

为什么设置为 **temperature=0.1**？
- 生成测试用例是**收敛性任务**（需要格式一致、逻辑严密）
- 高温度（>0.7）适合创意写作，低温度（0.0~0.3）适合结构化输出

### 2.3 结构化输出（Structured Output）

不依赖 LLM 的 function calling 或 JSON mode，而是用 **prompt 约束 + 正则提取 + json.loads** 三件套：
1. prompt 中明确要求"只返回一个 JSON 数组"
2. 正则匹配移除 ```json ... ``` 包裹
3. `json.loads` 转成 Python list[dict]

这种方案的优点：**不依赖特定模型 API**，任何 OpenAI-compatible 接口都能用。

---

## 3. 关键代码拆解：generate() 的 6 个步骤

```python
def generate(self, requirement_text: str) -> list[dict]:
```

### 步骤① RAG 检索

```python
results = self._rag.search(requirement_text, top_k=RAG_TOP_K)
documents = results.get("documents", [[]])[0]
```

- 把用户输入的"手机号+密码登录"作为查询文本
- 返回最相似的若干条文本片段（RAG_TOP_K默认为15，保证复杂规则多场景覆盖）
- `results["documents"]` 是 `[["doc1", "doc2", ...]]`（外层列表对应 query 数量），取 `[0]` 得到当前 query 的结果

### 步骤② 拼接参考上下文

```python
context_parts = [f"【参考知识{i}】{doc}" for i, doc in enumerate(documents, 1)]
context_str = "\n".join(context_parts)
```

- 给每条加编号，让 LLM 知道这是"参考资料"而非"用户需求"
- 编号方便 LLM 在推理时引用："根据【参考知识1】，密码长度应..."
- 没有检索结果时用兜底文本："（无相关参考知识）"

### 步骤③ 构建 messages

```python
messages = [
    {"role": "system", "content": "你是一名资深测试工程师..."},
    {"role": "user", "content": "## 任务说明\n## 原始需求\n..."},
]
```

- system 角色：持久行为约束（"你是 XX 专家"），贯穿整个对话
- user 角色：本次任务的具体输入（需求 + 上下文 + 格式要求）

### 步骤④ 调用 LLM

```python
reply = chat(messages, temperature=0.1)
```

- 低温 → 输出稳定 → JSON 格式更容易解析
- `chat()` 来自 `core.llm_api`，内置了重试和 .env 配置读取

### 步骤⑤ 解析 JSON

```python
def _extract_json(self, text: str) -> list[dict]:
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if match:
        text = match.group(1).strip()
    return json.loads(text)
```

正则解释：
- ` ``` ` — 匹配三个反引号开头
- `(?:json)?` — 可选的语言标记 "json"
- `\s*` — 可能的空白
- `([\s\S]*?)` — 非贪婪匹配任意字符（包括换行），捕获 JSON 内容
- ` ``` ` — 匹配三个反引号结尾

### 步骤⑥ 返回 + 重试

```python
try:
    return self._extract_json(reply)
except (json.JSONDecodeError, ValueError):
    reply = chat(messages, temperature=0.1)  # 重试一次
    return self._extract_json(reply)
```

- 重试策略：**只重试 1 次**（而非无限循环），避免 API 费用失控
- 两次都失败 → 抛出 `RuntimeError` 并附带原始回复，方便调试

---

## 4. 我可能遇到的坑？

### 坑1：LLM 返回的不是纯 JSON

**症状：** LLM 回复 "好的，以下是测试用例：\n```json\n[...]\n```"

**对策：** 正则提取 ` ```json ... ``` ` 代码块 + json.loads

**症状：** LLM 在 JSON 前后加了废话

**对策：** `re.search` 先找代码块，找不到再用整个文本尝试解析

### 坑2：LLM 返回的 JSON 中有注释或尾逗号

**症状：** `[{"title": "test", // 这是标题}]` → json.loads 报错

**对策：** 标准 JSON 不允许注释和尾逗号。在 prompt 中强调"只返回一个 JSON 数组"，temperature=0.1 降低 LLM 发散概率。如果仍频繁出现，可考虑用 `json5` 库代替标准 `json`。

### 坑3：RAG 检索结果为空

**症状：** 向量库是空的（没添加过文档），documents 返回空列表

**对策：** `_build_context` 中检查空列表，返回兜底提示"（无相关参考知识）"，让 LLM 凭自身知识生成用例，流水线不中断。

### 坑4：temperature 设置不当

| temperature | 效果 | 适合场景 |
|-------------|------|----------|
| 0.0 | 完全确定性输出（同 prompt 同输出） | JSON 生成、分类 |
| 0.1~0.3 | 高度确定，极小随机性 | 测试用例生成（本项目） |
| 0.7~1.0 | 有创意但格式不稳定 | 文案撰写 |
| 1.0+ | 发散性强，JSON 大概率格式错误 | 头脑风暴 |

本模块用 0.1，平衡了"格式稳定"和"用例多样性"。

---

## 5. 面试可聊的点

1. **"为什么不用 LangChain？"** → LangChain 的链式编排对这 6 步流水线来说过度抽象了——直接手写更透明、更好调试、没有魔法行为。30 行核心逻辑不需要框架。

2. **"RAG 检索不准确怎么办？"** → 调整 top_k、换用更强的 embedding 模型（如 text-embedding-3-small）、调优BM25/VECTOR权重比例，或用LLM重排序模型对候选片段做二次排序。本项目已实现BM25+向量混合召回+RRF融合+LLM重排。

3. **"怎么保证 LLM 输出格式？"** → 三层保障：① prompt 工程约束格式 ② regex 提取代码块 ③ JSON 解析失败自动重试。不依赖特定模型的 structured output 特性，保持 provider-agnostic。

4. **"temperature 为什么用 0.1 而不是 0？"** → 0.1 保留微量随机性，避免 LLM 进入"死循环"（每次都输出完全相同的错误），同时足够低以保证 JSON 格式稳定性。

---

## 项目踩坑与复盘

### 踩坑1：事实核查返回"无法验证"的用例

用淘宝规则PDF测试时，事实核查结果显示2条用例"无法验证"——它们的expected_result在知识库片段中找不到对应支撑。

**排查过程：**
1. 检查RAG检索结果——召回片段只覆盖"虚假交易定义"和"轻微处罚"，缺失"严重情节扣分""降权规则"等
2. 检查事实核查的上下文截断——`doc[:800]`只取了每条片段前800字符，且`docs[:10]`最多10条，对于信息密度高的规则文档不够
3. 检查prompt约束——虽然写了"严禁编造"，但LLM在知识库信息不足时仍然"编造"了部分处罚标准

**解决措施：**
- 将RAG_TOP_K从5调至15，增加召回覆盖广度
- 将事实核查的截断从`doc[:800]`改为`doc[:1200]`，`docs[:10]`改为`docs[:15]`，总上下文从6000扩至12000
- 在prompt中增加"若参考上下文中包含多档处罚标准，必须为每一档生成至少1条独立用例"

**教训：** 事实核查的准确度取决于两个因素——检索覆盖度（召回够不够全）和核查上下文（给LLM看的是否充分）。两个环节都要检查。

### 踩坑2：JSON解析重试后仍失败

LLM返回的JSON偶尔格式异常（多一个逗号、少一个引号），`_extract_json()`解析失败，触发一次非流式重试。重试后的输出有时仍有格式问题。

**解决过程：**
- `_extract_json()`中用正则`re.search(r"```(?:json)?\s*([\s\S]*?)```", text)`提取代码块
- `_parse_with_retry()`中失败后调用非流式`chat()`重试，temperature从0.1降为更确定的值
- 极端情况下返回RuntimeError并附带LLM原文，方便人工排查

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 设计并实现RAG+LLM测试用例自动生成流水线，串联检索→Prompt→生成→解析→核查完整链路 |
| 2 | 实现事实核查闭环：自动检测无法验证的用例，触发补充检索→重生成，降低幻觉率 |
| 3 | 通过强化prompt约束（必须引用来源+禁止臆造规范+数值精确复制），有效抑制LLM编造行为 |
| 4 | 设计PromptManager模板化架构，Prompt与业务代码解耦，改措辞零代码改动 |
| 5 | 实现JSON解析容错机制（正则提取+自动重试+兜底报错），保障输出可靠性 |

**技术栈标签：** `RAG` · `Prompt Engineering` · `LLM` · `测试用例生成` · `事实核查` · `JSON解析容错`

