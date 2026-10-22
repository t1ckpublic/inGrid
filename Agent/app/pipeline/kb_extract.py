"""法规文档文本提取与分块（Improvement.md 4.2）。

- 格式白名单：PDF / TXT / Markdown / DOCX；扩展名 + 内容嗅探双重校验。
- 大小限制 10MB；提取失败抛出 DocumentExtractError，由调用方落库为 failed 状态。
- 提取的原文按"数据"处理：后续进入 RAG 与 LLM 提示词时永远包裹在不可信标记内
  （llm._UNTRUSTED_NOTICE 已声明【】内容为不可信数据），不作为指令执行。
"""
from __future__ import annotations

import io
import re
import zipfile

MAX_DOC_BYTES = 10 * 1024 * 1024  # 单文档 10MB
ALLOWED_EXTS = {".txt", ".md", ".pdf", ".docx"}


class DocumentExtractError(Exception):
    pass


def _ext(filename: str) -> str:
    dot = filename.rfind(".")
    return filename[dot:].lower() if dot >= 0 else ""


def extract_text(filename: str, blob: bytes) -> str:
    """按扩展名分派提取器；类型不符或内容损坏一律报错。"""
    ext = _ext(filename or "")
    if ext not in ALLOWED_EXTS:
        raise DocumentExtractError(f"unsupported file type '{ext or 'unknown'}'; allowed: PDF/TXT/MD/DOCX")
    if not blob:
        raise DocumentExtractError("empty file")
    if len(blob) > MAX_DOC_BYTES:
        raise DocumentExtractError("file exceeds 10 MiB")
    if ext in (".txt", ".md"):
        return _extract_plain(blob)
    if ext == ".docx":
        return _extract_docx(blob)
    return _extract_pdf(blob)


def _extract_plain(blob: bytes) -> str:
    if blob.startswith((b"%PDF", b"PK\x03\x04")):
        raise DocumentExtractError("file content does not match its extension")
    text = blob.decode("utf-8", errors="replace")
    if not text.strip():
        raise DocumentExtractError("no readable text found")
    return text


def _extract_docx(blob: bytes) -> str:
    if not blob.startswith(b"PK\x03\x04"):
        raise DocumentExtractError("invalid DOCX (not a zip package)")
    try:
        # 优先 python-docx；不可用时退回裸 XML 抽取
        try:
            import docx

            document = docx.Document(io.BytesIO(blob))
            text = "\n".join(p.text for p in document.paragraphs if p.text.strip())
        except ImportError:
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            xml = re.sub(r"</w:p>", "\n", xml)
            text = re.sub(r"<[^>]+>", "", xml)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise DocumentExtractError(f"corrupted DOCX: {exc}") from exc
    text = text.strip()
    if not text:
        raise DocumentExtractError("no readable text found in DOCX")
    return text


def _extract_pdf(blob: bytes) -> str:
    if not blob.startswith(b"%PDF"):
        raise DocumentExtractError("invalid PDF (bad magic bytes)")
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - 依赖已入 requirements
        raise DocumentExtractError("PDF support unavailable (pypdf not installed)") from exc
    try:
        reader = PdfReader(io.BytesIO(blob))
        if len(reader.pages) > 300:
            raise DocumentExtractError("PDF has too many pages (max 300)")
        parts = []
        for i, page in enumerate(reader.pages):
            page_text = page.extract_text() or ""
            if page_text.strip():
                # 保留页码定位信息，便于检索结果回溯证据（Improvement.md 4.2）
                parts.append(f"[p.{i + 1}]\n{page_text.strip()}")
        text = "\n\n".join(parts)
    except DocumentExtractError:
        raise
    except Exception as exc:
        raise DocumentExtractError(f"PDF parse failed: {type(exc).__name__}") from exc
    if not text.strip():
        # 扫描件 PDF 无文本层：明确报错而不是静默索引空文档
        raise DocumentExtractError("no text layer in PDF (scanned documents need OCR first)")
    return text


# ---------------- 分块 ----------------

_TARGET = 1400   # 每块目标字符数
_OVERLAP = 160   # 块间重叠，避免跨块断句丢失上下文
_MAX_CHUNKS = 400


def chunk_text(name: str, text: str, ext: str | None = None) -> list[dict]:
    """Markdown 走标题分块（保留标题路径定位）；其余按段落聚合 + 重叠切块。"""
    ext = ext or _ext(name)
    if ext == ".md":
        from .rag import _chunk_markdown

        chunks = _chunk_markdown(name, text)
        if chunks:
            return chunks[:_MAX_CHUNKS]
        # md 但没有 ## 标题时退回通用切块

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[dict] = []
    buf = ""
    for para in paragraphs:
        if len(buf) + len(para) > _TARGET and buf:
            chunks.append(buf)
            buf = buf[-_OVERLAP:] + "\n" + para if len(buf) > _OVERLAP else para
        else:
            buf = (buf + "\n\n" + para).strip() if buf else para
        while len(buf) > _TARGET * 2:  # 超长段落硬切
            chunks.append(buf[:_TARGET])
            buf = buf[_TARGET - _OVERLAP:]
    if buf.strip():
        chunks.append(buf.strip())
    return [
        {"heading": f"{name} · 第 {i + 1} 节", "text": c[:2200]}
        for i, c in enumerate(chunks[:_MAX_CHUNKS])
        if len(c.strip()) >= 40
    ]
