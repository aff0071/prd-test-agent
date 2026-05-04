# Streamlit UI 学习笔记

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：Streamlit前端交互界面，实现用例展示、多格式导出与知识库管理
> **简历价值**：体现全栈能力、前端交互设计、数据处理与多格式导出工程实现

---

## 多格式导出功能

### 1. 这个模块解决了什么问题？

**痛点：** 之前只能导出 Excel 一种格式。但不同角色需要不同格式——开发想贴 Markdown 到 PR 描述里，自动化测试想用 JSON 驱动脚本，运维想要 YAML 写 CI 配置，产品想用 CSV 导入 Excel 做透视表。

**解决方案：** 在 UI 中把单个「导出 Excel」按钮扩展为 Excel / CSV / JSON / YAML / Markdown 五个并列按钮，一键下载任意格式，数据同源，不需要重复生成。

### 2. 核心技术原理（大白话类比）

#### 类比：菜单翻译员

```
你走进一家中餐馆，菜单上只有中文。
老板雇了一个翻译员，他会把同一份菜单翻译成：
- 英文（Excel）   → 给美国客人
- 日文（CSV）     → 给日本客人
- 法文（JSON）    → 给法国客人
- 西班牙文（YAML）→ 给西班牙客人
- 盲文（Markdown）→ 给视障客人

菜是一样的菜，只是输出格式不同。
```

#### DataFrame 是「中间语言」

所有导出的数据都来自同一个 `pd.DataFrame`：

```
test_cases (list[dict])               ← session_state 中的原始数据
        │
        ▼
_cases_to_df() → pd.DataFrame         ← 统一中间格式
        │
        ├─ to_excel()      → .xlsx    ← 已有逻辑，不动
        ├─ to_csv()        → .csv     ← 新增
        ├─ json.dumps()    → .json    ← 新增
        ├─ yaml.dump()     → .yaml    ← 新增
        └─ 手动拼 Markdown → .md      ← 新增
```

**核心原则：** 一份数据源，N 种输出。保证所有格式的内容完全一致，不会出现「Excel 里有 5 条，JSON 里只有 3 条」的 bug。

### 3. 关键代码拆解

#### 3.1 CSV 导出：BOM 头是关键

```python
def _df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    buf.write("﻿".encode("utf-8"))  # BOM for Excel
    buf.write(df.to_csv(index=False).encode("utf-8"))
    buf.seek(0)
    return buf.getvalue()
```

**为什么写 BOM？** 中文 Windows 的 Excel 默认用 GBK 编码打开 CSV。不加 BOM 头的话，用 Excel 打开 CSV 时中文会变成乱码。BOM（`﻿`）告诉 Excel：「我是 UTF-8 文件」，Excel 就能正确显示中文了。

#### 3.2 JSON 导出：ensure_ascii=False

```python
def _df_to_json_str(df: pd.DataFrame) -> str:
    cases = _df_to_cases(df)  # DataFrame 转回 list[dict]，JSON 更自然
    return json.dumps(cases, ensure_ascii=False, indent=2)
```

**为什么回退到 `_df_to_cases`？** DataFrame 直接 `to_json()` 输出的是行列结构，而用例列表 `[{title, steps, ...}, ...]` 更符合直觉，对下游自动化测试脚本更友好。

**关键参数：**
- `ensure_ascii=False`：中文不转义（否则"登录"变成 `登录`）
- `indent=2`：格式化输出，人眼可读

#### 3.3 YAML 导出：allow_unicode + sort_keys

```python
def _df_to_yaml_str(df: pd.DataFrame) -> str:
    cases = _df_to_cases(df)
    return yaml.dump(cases, allow_unicode=True, sort_keys=False,
                     default_flow_style=False)
```

**三个参数缺一不可：**
- `allow_unicode=True`：否则中文变成 `!!python/str "..."`
- `sort_keys=False`：保持字段顺序（title → steps → expected_result → priority）
- `default_flow_style=False`：用块状风格（缩进分层），不用流式（`{key: val, key: val}` 挤在一行）

#### 3.4 Markdown 导出：手动拼表格

```python
def _df_to_md_str(df: pd.DataFrame) -> str:
    lines = ["| 序号 | 标题 | 优先级 | 测试步骤 | 预期结果 |",
             "|------|------|--------|----------|----------|"]
    for _, row in df.iterrows():
        title = str(row["标题"]).replace("|", "\\|")
        steps = str(row["测试步骤"]).replace("\n", "<br>").replace("|", "\\|")
        ...
```

**两个转义细节：**
- `|` → `\|`：Markdown 表格的列分隔符是 `|`，如果单元格内容里也有 `|`，必须转义，否则表格会错位
- `\n` → `<br>`：Markdown 表格单元内换行用 `<br>`，直接换行会破坏表格结构

#### 3.5 UI 布局：5 列并列按钮

```python
ec1, ec2, ec3, ec4, ec5 = st.columns(5)
with ec1:
    st.download_button(label="Excel", ...)
with ec2:
    st.download_button(label="CSV", ...)
...
```

**为什么提前计算所有格式数据？** 避免用户点击按钮时才做转换——`st.download_button` 的 `data` 参数需要立即可用的数据。提前在 `review_col2` 的 with 块内完成所有格式转换，按钮渲染时数据已经就绪。

### 4. 常见踩坑预警

| 坑 | 症状 | 原因 | 解法 |
|----|------|------|------|
| **CSV 中文 Excel 乱码** | Excel 打开 CSV 全显示乱码 | Excel 默认 GBK，不认 UTF-8 | 文件头写入 BOM `﻿` |
| **YAML 中文变成 `!!python/str`** | YAML 文件里中文被转义 | `yaml.dump` 默认用 ASCII | 设置 `allow_unicode=True` |
| **JSON 中文变成 `\uXXXX`** | 输出的 JSON 不可读 | `json.dumps` 默认 `ensure_ascii=True` | 设置 `ensure_ascii=False` |
| **Markdown 表格列错位** | 渲染出来列对不齐 | 单元格里有 `\|` 字符未转义 | 用 `.replace("\|", "\\\|")` |
| **steps 换行撑破 MD 表格** | Markdown 表格渲染异常 | 步骤中的 `\n` 直接写进单元格 | 替换为 `<br>` |
| **pyyaml 未安装** | `ModuleNotFoundError: No module named 'yaml'` | 但实际已装 | `pip install pyyaml`，`requirements.txt` 已补 |
| **按钮太窄标签截断** | 5 列按钮文字显示不全 | Streamlit 自动缩放 | 用简短 label（"Excel" 而非 "导出 Excel"） |

---

## 项目踩坑与复盘

### 踩坑1：Streamlit session_state在rerun后丢失

生成测试用例后调用`st.rerun()`刷新UI，发现之前缓存的`search_meta`（RAG检索结果）丢失，溯源面板显示为空。

**排查：** `st.rerun()`会重新执行整个脚本，如果检索结果未存入`st.session_state`，就会被重置。

**解决：** 在`st.rerun()`之前将`generator.last_search_results`存入`st.session_state.search_meta`，并在UI渲染时从session_state读取。

### 踩坑2：双栏布局下的Streamlit列宽不稳定

左右栏比例设为`[4, 6]`后，在窄屏幕上左侧输入区被压缩、右侧表格展示不全。

**解决：** 使用`st.columns([4, 6], gap="large")`配合自适应CSS——左侧需求输入区最小宽度300px，右侧表格支持横向滚动。

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 实现Streamlit双栏人机共创界面（左输入+配置+微调，右表格+导出+评审） |
| 2 | 实现五格式一键导出（Excel/CSV/JSON/YAML/Markdown），统一DataFrame中间数据源 |
| 3 | 解决CSV UTF-8 BOM中文乱码、YAML Unicode转义等多个编码兼容问题 |
| 4 | 实现知识库溯源面板：折叠展示RAG检索片段（含来源、距离），提升AI可解释性 |

**技术栈标签：** `Streamlit` · `多格式导出` · `DataFrame` · `编码兼容` · `session_state` · `双栏布局`
