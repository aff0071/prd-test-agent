"""
文档解析器 — PDF / DOCX → 纯文本。

类比：扫描仪——把纸质文档（PDF/DOCX）扫成可检索的纯文本，
后续 RAG 模块负责"编目上架"。
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class DocumentParser:
    """将 PDF 和 DOCX 文件解析为纯文本。

    支持格式：.pdf（pdfplumber）、.docx（python-docx）
    """

    SUPPORTED_SUFFIXES: set[str] = {".pdf", ".docx"}

    def parse(self, file_path: str) -> str:
        """解析文档主入口，根据文件扩展名分派解析器。

        Args:
            file_path: PDF 或 DOCX 文件的路径

        Returns:
            提取的纯文本内容

        Raises:
            ValueError: 不支持的文件格式
            FileNotFoundError: 文件不存在
            RuntimeError: 解析过程中发生错误
        """
        path: Path = Path(file_path)
        suffix: str = path.suffix.lower()

        if suffix not in self.SUPPORTED_SUFFIXES:
            raise ValueError(
                f"Unsupported file format: {suffix!r}. "
                f"Supported formats: {', '.join(sorted(self.SUPPORTED_SUFFIXES))}"
            )

        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        logger.info("Parsing document: %s", path.name)

        if suffix == ".pdf":
            return self._parse_pdf(path)
        else:
            return self._parse_docx(path)

    def _parse_pdf(self, path: Path) -> str:
        """使用 pdfplumber 逐页提取 PDF 文本。

        Args:
            path: PDF 文件 Path 对象

        Returns:
            所有页面文本以双换行拼接

        Raises:
            ImportError: pdfplumber 未安装
            RuntimeError: PDF 解析失败
        """
        try:
            import pdfplumber
        except ImportError:
            raise ImportError(
                "pdfplumber is required for PDF parsing. "
                "Install it with: pip install pdfplumber"
            )

        pages_text: list[str] = []
        try:
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    text: str | None = page.extract_text()
                    if text:
                        pages_text.append(text)
        except Exception:
            logger.exception("Failed to parse PDF: %s", path.name)
            raise RuntimeError(f"Failed to parse PDF file: {path.name}") from None

        logger.info("Extracted %d pages from PDF: %s", len(pages_text), path.name)
        return "\n\n".join(pages_text)

    def _parse_docx(self, path: Path) -> str:
        """使用 python-docx 逐段提取 DOCX 文本。

        Args:
            path: DOCX 文件 Path 对象

        Returns:
            所有非空段落文本以双换行拼接

        Raises:
            ImportError: python-docx 未安装
            RuntimeError: DOCX 解析失败
        """
        try:
            from docx import Document
        except ImportError:
            raise ImportError(
                "python-docx is required for DOCX parsing. "
                "Install it with: pip install python-docx"
            )

        paragraphs: list[str] = []
        try:
            doc = Document(path)
            for para in doc.paragraphs:
                text: str = para.text.strip()
                if text:
                    paragraphs.append(text)
        except Exception:
            logger.exception("Failed to parse DOCX: %s", path.name)
            raise RuntimeError(f"Failed to parse DOCX file: {path.name}") from None

        logger.info(
            "Extracted %d paragraphs from DOCX: %s", len(paragraphs), path.name
        )
        return "\n\n".join(paragraphs)
