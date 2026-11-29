"""Bounded text-only parsing. Offset units are NFC Unicode codepoints, half-open."""
import hashlib
import re
import unicodedata

from schemas.models import JudgmentParagraph, ParsedDocument
from summarization.config import SummaryConfig
from summarization.errors import SummaryError


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_document(data: bytes, media_type: str, config: SummaryConfig) -> ParsedDocument:
    if len(data) > config.max_bytes:
        raise SummaryError("FILE_TOO_LARGE")
    if not data:
        raise SummaryError("EMPTY_DOCUMENT")
    pages: list[str] = []
    media_type = media_type.split(";", 1)[0].strip().lower()
    if media_type == "text/plain":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise SummaryError("UNSUPPORTED_FILE_TYPE") from None
        if any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in text):
            raise SummaryError("UNSUPPORTED_FILE_TYPE")
        pages = [text]
    elif media_type == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise SummaryError("UNSUPPORTED_FILE_TYPE")
        # Lazy dependency: TXT/contract tests do not need PyMuPDF.
        import fitz

        try:
            with fitz.open(stream=data, filetype="pdf") as pdf:
                if pdf.needs_pass:
                    raise SummaryError("DOCUMENT_PARSE_FAILED")
                if pdf.page_count > config.max_pages:
                    raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
                chars = 0
                for page in pdf:
                    text = page.get_text("text", sort=True)
                    image_area = sum(max(0, info["bbox"][2] - info["bbox"][0]) * max(0, info["bbox"][3] - info["bbox"][1])
                                     for info in page.get_image_info())
                    # Small logos/seals are decorative. Large raster regions may
                    # contain omitted judgment text even on an otherwise text page.
                    if (image_area / max(page.rect.get_area(), 1) > config.max_image_area_fraction
                            or (page.get_images() and not text.strip())
                            or (not text.strip() and page.get_drawings())):
                        raise SummaryError("OCR_REQUIRED")
                    chars += len(text)
                    if chars > config.max_chars:
                        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
                    pages.append(text)
        except SummaryError:
            raise
        except Exception:
            raise SummaryError("DOCUMENT_PARSE_FAILED") from None
    else:
        raise SummaryError("UNSUPPORTED_FILE_TYPE")

    paragraphs = []
    parts: list[str] = []
    position = 0
    for page_no, page_text in enumerate(pages, 1):
        text = unicodedata.normalize("NFC", page_text.replace("\r\n", "\n").replace("\r", "\n"))
        # Each nonblank line/block remains addressable; do not deduplicate headers.
        for number, block in enumerate(re.split(r"\n+", text), 1):
            if not block.strip():
                continue
            if parts:
                position += 1
            paragraphs.append(JudgmentParagraph(paragraph_id=f"P{page_no:03}_{number:03}", page=page_no,
                                               text=block, char_start=position, char_end=position + len(block)))
            parts.append(block)
            position += len(block)
    normalized = "\n".join(parts)
    if not normalized.strip():
        raise SummaryError("EMPTY_DOCUMENT")
    if len(normalized) > config.max_chars:
        raise SummaryError("DOCUMENT_LIMIT_EXCEEDED")
    digest = sha256(data)
    return ParsedDocument(document_id=f"judgment_{digest[:24]}", document_sha256=digest,
                          normalized_text_sha256=sha256(normalized.encode()), normalized_text=normalized,
                          paragraphs=paragraphs)
