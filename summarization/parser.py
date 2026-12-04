"""Bounded text-only parsing. Offset units are NFC Unicode codepoints, half-open."""
import hashlib
import re
import unicodedata

from schemas.models import JudgmentParagraph, ParsedDocument
from summarization.config import SummaryConfig
from summarization.errors import SummaryError


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_PAGE_NUM_LINE_RE = re.compile(r"^\s*(?:Trang\s*)?\d{1,4}\s*(?:/\s*\d{1,4})?\s*$", re.IGNORECASE)
_SENTENCE_END_CHARS = frozenset(".:;?!…\"”")
_SECTION_HEADING_PREFIXES = (
    "CỘNG HÒA",
    "ĐỘC LẬP",
    "TÒA ÁN",
    "TOÀ ÁN",
    "BẢN ÁN",
    "QUYẾT ĐỊNH",
    "NHÂN DANH",
    "NHẬN THẤY",
    "XÉT THẤY",
    "NỘI DUNG VỤ ÁN",
    "NHẬN ĐỊNH CỦA TÒA ÁN",
    "NHẬN ĐỊNH CỦA TOÀ ÁN",
    "VÌ CÁC LẼ TRÊN",
    "TUYÊN XỬ",
)
_LEGAL_ITEM_START_RE = re.compile(
    r"^(?:(?:Điều|Khoản|Mục|Chương)\s+[\dIVXivx]+|[-+*•]\s+|\d+[.)]\s+|[a-zđ]\)\s+)",
    re.IGNORECASE,
)


def _normalize_pdf_line_wraps(text: str) -> str:
    """Drop standalone page-number lines and rejoin hard-wrapped PDF prose lines safely."""
    tokens: list[tuple[str, bool]] = []
    saw_page_break = False
    for segment in re.split(r"\r\n|\r|\n", text):
        parts = re.split(r"[\x0c\x0b\x85]", segment)
        for idx, part in enumerate(parts):
            if idx > 0:
                saw_page_break = True
            if not part.strip():
                if tokens and not saw_page_break:
                    tokens.append(("", False))
                continue
            if _PAGE_NUM_LINE_RE.match(part):
                saw_page_break = True
                continue
            tokens.append((part, saw_page_break))
            saw_page_break = False

    out_lines: list[str] = []
    saw_blank_since_last = False
    for raw_line, had_page_break in tokens:
        if raw_line == "":
            if out_lines and not saw_blank_since_last:
                out_lines.append("")
                saw_blank_since_last = True
            continue
        if not out_lines or (saw_blank_since_last and not had_page_break):
            out_lines.append(raw_line)
            saw_blank_since_last = False
            continue
        prev_idx = len(out_lines) - 1
        while prev_idx >= 0 and out_lines[prev_idx] == "":
            prev_idx -= 1
        if prev_idx < 0:
            out_lines.append(raw_line)
            saw_blank_since_last = False
            continue
        prev_s = out_lines[prev_idx].strip()
        next_s = raw_line.strip()
        can_merge = (
            bool(prev_s)
            and bool(next_s)
            and prev_s[-1] not in _SENTENCE_END_CHARS
            and not next_s.startswith(_SECTION_HEADING_PREFIXES)
            and not _LEGAL_ITEM_START_RE.match(next_s)
            and not (next_s.endswith(":") and len(next_s) <= 50)
            and (len(prev_s) >= 40 or had_page_break or (next_s[0].islower() and len(prev_s) >= 25))
        )
        if can_merge:
            del out_lines[prev_idx + 1 :]
            out_lines[prev_idx] = re.sub(r"[ \t]{2,}", " ", f"{prev_s} {next_s}")
            saw_blank_since_last = False
        else:
            out_lines.append(raw_line)
            saw_blank_since_last = False
    return "\n".join(out_lines)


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
        if "\x00" in text:
            raise SummaryError("UNSUPPORTED_FILE_TYPE")
        # Normalize benign DOS-EOF / control chars while preserving form-feed/vtab markers for wrap cleanup.
        text = text.replace("\x1a", "")
        bad_cc = [c for c in text if unicodedata.category(c) == "Cc" and c not in "\t\r\n\x0c\x0b\x85"]
        if bad_cc:
            if len(text) < 64 or len(bad_cc) / len(text) > 0.01:
                raise SummaryError("UNSUPPORTED_FILE_TYPE")
            text = "".join(
                c for c in text if not (unicodedata.category(c) == "Cc" and c not in "\t\r\n\x0c\x0b\x85")
            )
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
        text = _normalize_pdf_line_wraps(unicodedata.normalize("NFC", page_text))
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
