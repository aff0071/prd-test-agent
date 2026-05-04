# 文档解析模块学习笔记

> **所属项目**：prd-test-agent（AI驱动的测试用例自动生成工具）
> **模块定位**：文档解析引擎，统一PDF/DOCX到纯文本的转换
> **简历价值**：体现策略模式设计、多格式兼容、异常处理工程化能力

---

## 1. 为什么 PDF 提取比 DOCX 难：两种根本不同的文件哲学

### 1.1 PDF：画布上的散落字符

PDF 诞生自 Adobe 的 PostScript 血统，它的核心使命是 **"在任何设备上像素级一致"**。为了实现这一点，PDF 牺牲了文档结构：

```
PDF 不是一个文档格式，它是一个页面描述语言。

你把 Word 转成 PDF 的过程，相当于把一座有钢筋水泥结构的建筑
拆成一块块砖，然后记录每块砖的 GPS 坐标。
```

具体来说，PDF 内部不存 "Hello World" 这个整体，而是存 11 条独立的指令：

```
/H      (x=72,  y=600, font=Helvetica, size=12)
/e      (x=82,  y=600, font=Helvetica, size=12)
/l      (x=92,  y=600, font=Helvetica, size=12)
/l      (x=102, y=600, font=Helvetica, size=12)
/o      (x=112, y=600, font=Helvetica, size=12)
/space  (x=122, y=600, font=Helvetica, size=12)
/W      (x=128, y=600, font=Helvetica, size=12)
...
```

每个字符只知道 "我在页面的哪个坐标"，不知道 "我在哪个段落、哪个句子、哪个单词里"。**结构信息在生成 PDF 的那一刻就被丢弃了。**

### 1.2 pdfplumber 的逆向工程：从坐标重建语义

pdfplumber 做的事情本质上是一场 **考古发掘**——从散落的字符坐标反推原始文档的结构：

```
阶段 1: 字符聚类（Char → Word）
  水平相邻且间距小于一个空格的字符 → 合并为同一个单词

阶段 2: 行检测（Word → Line）
  y 坐标相近（同一基线）的单词 → 合并为同一行

阶段 3: 段落检测（Line → Paragraph）
  行间距突然变大 → 段落边界
  行首缩进 → 段落开始

阶段 4: 列检测（Detect Columns）
  水平方向两个不重叠的文本块 → 多栏布局

阶段 5: 表格重建（Detect Tables）
  对齐的矩形 + 水平/垂直线条 → 表格单元格
```

**一句话总结：PDF 提取 = 坐标聚类重建，本质是逆向工程。**

### 1.3 常见的坑

| 问题 | 原因 | 解法 |
|------|------|------|
| **无文本层** | 扫描版 PDF 内部是图片，没有字符坐标 | 只能走 OCR |
| **提取顺序乱** | 多栏布局时仅按坐标扫描会错位 | 启用 pdfplumber 的列检测 |
| **提取出乱码** | PDF 使用了自定义字体编码（如 CMap），字符码到 Unicode 的映射缺失 | 检查字体嵌入情况 |
| **表格识别失败** | 无边框表格没有线条辅助检测 | 调参或改用 camelot |

---

## 2. DOCX：结构天生的现代格式

### 2.1 DOCX = ZIP + XML

和 PDF 截然相反，`.docx` 文件本质上是一个藏在 ZIP 里的 XML 文档集合：

```
report.docx  ──→  改名为 report.zip  ──→  解压 →
  ├── [Content_Types].xml
  ├── _rels/.rels
  ├── word/
  │   ├── document.xml    ← 文档正文（核心）
  │   ├── styles.xml      ← 样式定义
  │   ├── numbering.xml   ← 列表编号
  │   ├── header1.xml     ← 页眉
  │   └── media/          ← 嵌入的图片
  └── docProps/
      ├── core.xml        ← 作者、标题等元数据
      └── app.xml
```

### 2.2 OOXML 的文档结构

核心文件 `word/document.xml` 使用严格的 XML 层级组织文本：

```xml
<w:document>
  <w:body>
    <w:p>                           <!-- 段落：明确的边界 -->
      <w:pPr>
        <w:pStyle w:val="Heading1"/>  <!-- 段落样式：Heading 1 -->
      </w:pPr>
      <w:r>                          <!-- Run：一段连续相同格式的文本 -->
        <w:rPr>
          <w:b/>                     <!-- Run 属性：加粗 -->
        </w:rPr>
        <w:t>Introduction</w:t>      <!-- 实际文本内容 -->
      </w:r>
    </w:p>
    <w:p>
      <w:r>
        <w:t>This is the first paragraph.</w:t>
      </w:r>
    </w:p>
    <w:tbl>                          <!-- 表格：直接有标签 -->
      <w:tr>...</w:tr>
    </w:tbl>
  </w:body>
</w:document>
```

### 2.3 python-docx：直接遍历 XML 树

对比 pdfplumber 的五阶段考古，python-docx 的提取是 **直通车**：

```python
from docx import Document

doc = Document("report.docx")
for paragraph in doc.paragraphs:
    print(paragraph.text)       # 无需坐标计算，无需聚类
    print(paragraph.style.name) # "Heading 1", "Normal" — 样式信息白送
```

```
DOCX 提取流程：
  Document(path) → .paragraphs 属性 → .text 属性
  全程无需推断，XML 标签交代了一切。
```

---

## 3. pdfplumber vs python-docx 对比总结

| 维度 | PDF（pdfplumber） | DOCX（python-docx） |
|------|-------------------|---------------------|
| **文本存储** | 字符坐标 + 字体 + 画布指令 | `<w:t>` 标签，嵌套在 `<w:p>` → `<w:r>` 中 |
| **段落识别** | 从行间距和缩进**推断** | `<w:p>` 标签**显式标记** |
| **表格识别** | 从视觉线索**推断**（对齐矩形 + 线条） | `<w:tbl>` / `<w:tr>` / `<w:tc>` 标签**显式标记** |
| **样式信息** | 无（需要从字体/大小推断） | `<w:pPr>` / `<w:rPr>` 中的 style ID **可直接读取** |
| **提取准确率** | 依赖排版复杂度，70%~95% | 接近 100% |
| **提取速度** | 较慢（坐标排序 + 聚类计算） | 极快（纯 XML 解析） |
| **核心依赖** | pdfminer.six + pdfplumber | lxml + python-docx |

**本质差异：PDF 需要重建结构，DOCX 天生就是结构化的。**

---

## 4. 为什么暂不集成 OCR

### 4.1 当前方案能覆盖的场景

pdfplumber 提取的是 PDF 中**嵌入的文本层**。任何通过正常软件生成的 PDF（Word 导出、网页打印、LaTeX 编译）都有这个文本层：

```
数字化 PDF（有文本层）  →  pdfplumber 直接提取  ✓ 当前方案已覆盖
扫描件 PDF（无文本层）  →  只能走 OCR          ✗ 暂不覆盖
```

### 4.2 OCR 的五个代价

| 代价 | 具体影响 |
|------|----------|
| **系统依赖** | Tesseract 是 C++ 程序，`brew install tesseract` 或下载 exe，不能 `pip install` 解决 |
| **语言包** | 英文 `eng.traineddata`（~4MB），中文 `chi_sim.traineddata`（~15MB），每加一种语言多一份维护 |
| **速度差距** | 单页 PDF 文本提取 ~50ms vs 单页扫描件 OCR ~2~10 秒，差 **40~200 倍** |
| **准确率上限** | 英文 ~97%，中文 ~90~95%，数字/符号容易误识别，需要后处理纠错 |
| **维护负担** | 多一层安装文档、CI 环境配置、Docker 层；团队成员每次换机器都要重装 |

### 4.3 为什么是"暂不"而不是"永不"

做了**预留设计**，未来接入时只需扩展，不改现有逻辑：

```python
def parse(self, file_path: str, ocr: bool = False) -> str:
    ...
    if suffix == ".pdf":
        text = self._parse_pdf(path)        # 先走文本层
        if not text.strip() and ocr:         # 空文本 + 明确要求 OCR
            text = self._parse_pdf_ocr(path) # 再走 OCR（未来实现）
        return text
```

**设计原则：默认路径保持轻量，重型功能按需启用。**

---

## 5. DocumentParser 的设计思路

### 5.1 策略模式：一个入口，内部多路

```python
class DocumentParser:
    SUPPORTED_SUFFIXES = {".pdf", ".docx"}  # 白名单集中管理

    def parse(self, file_path: str) -> str:
        path = Path(file_path)
        suffix = path.suffix.lower()          # ← 判断后缀

        if suffix not in self.SUPPORTED_SUFFIXES:  # ← 白名单校验
            raise ValueError(f"Unsupported: {suffix!r}")

        if not path.exists():                 # ← 文件存在性校验
            raise FileNotFoundError(file_path)

        if suffix == ".pdf":
            return self._parse_pdf(path)       # ← 分派到 PDF 处理器
        else:
            return self._parse_docx(path)      # ← 分派到 DOCX 处理器
```

设计要点：
- **单一入口**：调用方不需要 `if pdf: ... elif docx: ...`，一个 `parse()` 搞定
- **白名单扩展性**：新增格式只需在 `SUPPORTED_SUFFIXES` 加一个后缀 + 写一个 `_parse_xxx()` 方法，主逻辑不变
- **fail-fast**：参数校验和文件检查在分派之前完成，非法输入立刻报错

### 5.2 延迟导入：不用的库不加载

```python
def _parse_pdf(self, path: Path) -> str:
    try:
        import pdfplumber       # ← import 写在方法内部
    except ImportError:
        raise ImportError(
            "pdfplumber is required for PDF parsing. "
            "Install it with: pip install pdfplumber"
        )
    ...

def _parse_docx(self, path: Path) -> str:
    try:
        from docx import Document  # ← 同样是方法内 import
    except ImportError:
        raise ImportError(
            "python-docx is required for DOCX parsing. "
            "Install it with: pip install python-docx"
        )
    ...
```

三个好处：
1. **按需加载**：只解析 DOCX 时 pdfplumber 永远不会被 import，省内存省启动时间
2. **友好报错**：把晦涩的 `ModuleNotFoundError: No module named 'pdfplumber'` 转成带操作指令的可读提示
3. **可选依赖**：缺失 pdfplumber 不影响 DOCX 解析功能，反之亦然

### 5.3 三级异常处理

```
层级 1 — 参数校验层（parse 入口）
  ├── 后缀不在白名单 → ValueError（调用方错误，无需日志）
  └── 文件不存在     → FileNotFoundError（调用方错误，无需日志）

层级 2 — 依赖检查层（私有方法入口）
  ├── 缺少 pdfplumber → ImportError（环境错误，带安装提示）
  └── 缺少 python-docx → ImportError（环境错误，带安装提示）

层级 3 — 解析保护层（私有方法 try/except）
  └── pdfplumber 内部崩溃 → RuntimeError（异常隔离，原始错误记日志）
```

### 5.4 异常隔离：`from None` 的用法

```python
try:
    with pdfplumber.open(path) as pdf:
        ...
except Exception:
    logger.exception("Failed to parse PDF: %s", path.name)
    raise RuntimeError(f"Failed to parse PDF file: {path.name}") from None
```

`from None` 的作用：对外只暴露一句清晰的 `RuntimeError`，pdfplumber 内部的几十行调用栈通过 `logger.exception()` 记录到日志文件。调用方和调试者各取所需，互不污染。

---

### 面试三问三答

**Q1："为什么 PDF 文本提取比 Word 困难？"**

> PDF 是页面描述语言，文本存储为带坐标的孤立字符，段落、表格等结构信息全部丢失，需要像考古一样从坐标聚类重建；DOCX 是 ZIP 压缩的 XML 文档，`<w:p>` / `<w:tbl>` 等标签直接标记了结构，遍历 XML 树即可获取，无需推断。

**Q2："为什么不加 OCR？"**

> 数字生成的 PDF 都有嵌入文本层，pdfplumber 可以直接提取，覆盖绝大多数场景。OCR（Tesseract）需要系统级安装、语言包配置，速度比文本提取慢 40~200 倍，中文准确率仅 90~95%。作为一个需要额外维护成本的"最后手段"，更适合做成可选扩展而非默认路径。代码中已预留 `parse(file_path, ocr=False)` 接口。

**Q3："如果未来要支持更多格式（如 EPUB、Markdown），怎么扩？"**

> 在 `SUPPORTED_SUFFIXES` 加后缀，实现对应的 `_parse_epub()` / `_parse_md()` 私有方法即可。`parse()` 的分派逻辑不用动，策略模式的核心价值就是格式扩展时无需修改调用方代码。

---

## 关键要点

1. **PDF 提取 = 坐标重建**：从散落的字符 GPS 坐标反推段落、行、单词的层级结构
2. **DOCX 提取 = XML 遍历**：OOXML 直接用标签标记了所有结构，准确率接近 100%
3. **OCR 暂时不加**：覆盖场景有限（只有扫描件）、系统依赖重（Tesseract C++）、速度差距大（~100 倍），预留了按需启用的接口
4. **策略模式 + 延迟导入 + 三级异常处理**：入口统一、依赖按需加载、错误信息分层隔离
5. **格式扩展只需两步**：白名单加后缀 + 写 `_parse_xxx()` 方法，主逻辑零改动

---

## 项目踩坑与复盘

### 踩坑1：PDF中文提取乱码

测试时某份中文PDF的提取结果出现大量乱码和方框字符。

**排查：** 该PDF使用了自定义CMap字体编码，字符码到Unicode的映射缺失，pdfplumber无法还原。

**解决：** 确认这是PDF生成工具的问题（非标准字体嵌入）。对这类PDF，在`_parse_pdf()`中添加字符过滤——移除不可打印字符和私用区（PUA）码点。对于频繁出现乱码的场景，预留`ocr=True`参数接口走Tesseract后备。

---

## 简历可复用亮点

| 序号 | 亮点（可直接写入简历） |
|------|----------------------|
| 1 | 实现策略模式文档解析引擎，统一`parse()`接口自动适配PDF/DOCX两种格式 |
| 2 | 设计延迟导入+三级异常处理机制，依赖按需加载，错误信息分层隔离 |
| 3 | 中文PDF乱码排查与过滤方案设计，预留OCR后备接口 |

**技术栈标签：** `策略模式` · `pdfplumber` · `python-docx` · `PDF逆向工程` · `延迟导入` · `异常隔离`
