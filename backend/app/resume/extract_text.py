"""PDF (pdfplumber) and DOCX (python-docx) text extraction and quality checks."""

import asyncio
import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from xml.etree import ElementTree

import docx
import pdfplumber
from docx.table import Table
from docx.text.paragraph import Paragraph
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfminer.pdfparser import PDFSyntaxError
from pdfminer.psparser import PSEOF
from pdfplumber.utils.exceptions import PdfminerException

from app.core.config import Settings
from app.resume.pii_mask import mask_sensitive_ids

ExtractionMethod = Literal["pdfplumber", "docx", "multimodal"]


class ResumeExtractionError(Exception):
    """Domain error raised with standardized error_code during extraction."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass(frozen=True)
class ExtractionResult:
    """Normalized extracted resume text and metadata."""

    text: str
    method: ExtractionMethod
    truncated: bool = False


class MultimodalExtractor(Protocol):
    """Fallback interface for OCR/multimodal PDF extraction (wired to Gemini in M3)."""

    async def extract_pdf(self, pdf_bytes: bytes) -> str | None:
        """Extract plain text from scanned/image PDFs, or return None if unavailable."""
        ...


class DisabledMultimodalExtractor:
    """Default M2 extractor returning None until M3 enables Gemini multimodal fallback."""

    async def extract_pdf(self, pdf_bytes: bytes) -> str | None:
        """Signal that live multimodal extraction is deferred to M3."""
        del pdf_bytes
        return None


def _iter_exception_chain(exc: BaseException) -> list[BaseException]:
    seen: set[int] = set()
    stack: list[BaseException] = [exc]
    chain: list[BaseException] = []
    while stack:
        cur = stack.pop()
        if id(cur) in seen:
            continue
        seen.add(id(cur))
        chain.append(cur)
        if cur.__cause__ is not None:
            stack.append(cur.__cause__)
        if cur.__context__ is not None:
            stack.append(cur.__context__)
        for arg in getattr(cur, "args", ()):
            if isinstance(arg, BaseException):
                stack.append(arg)
    return chain


def _unwrap_pdf_exception(exc: BaseException) -> ResumeExtractionError:
    """Map PdfminerException chains to RESUME_ENCRYPTED or RESUME_CORRUPT."""
    chain = _iter_exception_chain(exc)
    for item in chain:
        if isinstance(item, PDFPasswordIncorrect):
            return ResumeExtractionError(
                "RESUME_ENCRYPTED",
                "This PDF is password-protected. Please remove the password and upload again.",
            )
    for item in chain:
        if isinstance(item, (PDFSyntaxError, PSEOF, PdfminerException)):
            return ResumeExtractionError(
                "RESUME_CORRUPT",
                "We couldn't read this PDF file. Please export a fresh copy and try again.",
            )
    return ResumeExtractionError(
        "RESUME_CORRUPT",
        "We couldn't read this PDF file. Please export a fresh copy and try again.",
    )


def _normalize_whitespace(raw: str) -> str:
    cleaned = raw.replace("\x00", "")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.splitlines()]
    collapsed: list[str] = []
    blank_streak = 0
    for line in lines:
        if not line:
            blank_streak += 1
            if blank_streak <= 1:
                collapsed.append("")
        else:
            blank_streak = 0
            collapsed.append(line)
    return "\n".join(collapsed).strip()


def is_extraction_garbled_or_short(
    text: str,
    *,
    min_chars: int = 200,
    min_alpha_ratio: float = 0.65,
) -> bool:
    """Return True when extracted text is too short or non-alphanumeric (likely scanned PDF)."""
    non_ws = [ch for ch in text if not ch.isspace()]
    if len(non_ws) < min_chars:
        return True
    alpha_count = sum(1 for ch in non_ws if ch.isalpha())
    return (alpha_count / len(non_ws)) < min_alpha_ratio


def _has_true_vertical_gutter(words: list[dict[str, Any]], split_x: float) -> bool:
    """Return True when left/right columns are separated by a >=24pt vertical blank strip."""
    left_words = [w for w in words if float(w["x1"]) <= split_x - 10]
    right_words = [w for w in words if float(w["x0"]) >= split_x + 10]
    crossing_words = [
        w for w in words if float(w["x0"]) < split_x + 10 and float(w["x1"]) > split_x - 10
    ]
    if (
        len(left_words) < 8
        or len(right_words) < 8
        or len(crossing_words) > max(2, len(words) // 25)
    ):
        return False

    # Verify adjacent words on the same line never bridge the gutter with normal word spacing
    by_line: dict[int, list[dict[str, Any]]] = {}
    for w in words:
        line_key = round(float(w["top"]) / 4.0)
        by_line.setdefault(line_key, []).append(w)

    bridged_lines = 0
    for line_words in by_line.values():
        ordered = sorted(line_words, key=lambda item: float(item["x0"]))
        for prev, nxt in zip(ordered, ordered[1:], strict=False):
            if (
                float(prev["x1"]) <= split_x <= float(nxt["x0"])
                and float(nxt["x0"]) - float(prev["x1"]) < 24.0
            ):
                bridged_lines += 1
                break
    return bridged_lines <= max(1, len(by_line) // 10)


def _extract_pdf_page_text(page: Any) -> str:
    """Extract text from a single pdfplumber page, handling two-column layouts cleanly."""
    words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
    width = float(page.width or 0)
    if width > 0 and len(words) >= 20 and not (page.extract_tables() or []):
        midpoint = width * 0.5
        if _has_true_vertical_gutter(words, midpoint):
            left_text = page.crop((0, 0, midpoint, page.height)).extract_text() or ""
            right_text = page.crop((midpoint, 0, width, page.height)).extract_text() or ""
            combined = f"{left_text}\n{right_text}".strip()
            if combined:
                return combined

    text = page.extract_text() or ""
    if text.strip():
        return str(text)

    tables = page.extract_tables() or []
    table_lines: list[str] = []
    for table in tables:
        for row in table:
            cells = [str(cell).strip() for cell in row if cell and str(cell).strip()]
            if cells:
                table_lines.append(" | ".join(cells))
    return "\n".join(table_lines)


def _extract_pdf_sync(pdf_bytes: bytes, *, max_pdf_pages: int) -> str:
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            if len(pdf.pages) > max_pdf_pages:
                raise ResumeExtractionError(
                    "RESUME_TOO_MANY_PAGES",
                    f"Resume PDFs are limited to {max_pdf_pages} pages (found {len(pdf.pages)}).",
                )
            page_chunks = [_extract_pdf_page_text(page) for page in pdf.pages]
    except ResumeExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001 - pdfplumber wraps pdfminer errors dynamically
        raise _unwrap_pdf_exception(exc) from exc

    return _normalize_whitespace("\n\n".join(chunk for chunk in page_chunks if chunk.strip()))


def _extract_docx_table_lines(table: Table) -> list[str]:
    lines: list[str] = []
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
        if cells:
            lines.append(" | ".join(cells))
    return lines


def _collect_section_parts(container: Any) -> list[str]:
    if container is None:
        return []
    collected: list[str] = []
    for p in container.paragraphs:
        if p.text.strip():
            collected.append(p.text.strip())
    for table in container.tables:
        collected.extend(_extract_docx_table_lines(table))
    return collected


def _extract_docx_sync(docx_bytes: bytes) -> str:
    try:
        doc = docx.Document(io.BytesIO(docx_bytes))
    except Exception as exc:  # noqa: BLE001
        raise ResumeExtractionError(
            "RESUME_CORRUPT",
            "We couldn't open this DOCX file. Please re-save as .docx and try again.",
        ) from exc

    parts: list[str] = []
    for section in doc.sections:
        parts.extend(_collect_section_parts(section.header))
        parts.extend(_collect_section_parts(section.first_page_header))

    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            if block.text.strip():
                parts.append(block.text.strip())
        elif isinstance(block, Table):
            parts.extend(_extract_docx_table_lines(block))

    for section in doc.sections:
        parts.extend(_collect_section_parts(section.footer))
        parts.extend(_collect_section_parts(section.first_page_footer))

    # Deduplicate consecutive identical header/footer lines across multi-page sections
    deduped: list[str] = []
    for line in parts:
        if not deduped or deduped[-1] != line:
            deduped.append(line)
    return _normalize_whitespace("\n".join(deduped))


def validate_docx_container(
    docx_bytes: bytes,
    *,
    max_uncompressed_bytes: int = 25 * 1024 * 1024,
) -> None:
    """Validate ZIP container structure and guard against zip bombs in DOCX files."""
    if not docx_bytes.startswith(b"PK\x03\x04"):
        raise ResumeExtractionError(
            "INVALID_FILE_TYPE",
            "The uploaded .docx file is not a valid ZIP-based Word document.",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
            names = set(zf.namelist())
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ResumeExtractionError(
                    "INVALID_FILE_TYPE",
                    "The uploaded file does not appear to be a valid Word (.docx) document.",
                )
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > max_uncompressed_bytes:
                raise ResumeExtractionError(
                    "RESUME_CORRUPT",
                    "The uploaded .docx expands beyond safe size limits.",
                )
            # Parse root XML sanity check without executing external entities
            ElementTree.fromstring(zf.read("[Content_Types].xml"))
    except ResumeExtractionError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError) as exc:
        raise ResumeExtractionError(
            "RESUME_CORRUPT",
            "We couldn't read this .docx archive. Please re-save and upload again.",
        ) from exc


def _cap_text(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars].rstrip(), True


async def extract_resume_text(
    file_bytes: bytes,
    *,
    kind: Literal["pdf", "docx"],
    settings: Settings,
    multimodal_extractor: MultimodalExtractor | None = None,
) -> ExtractionResult:
    """Extract, validate, mask sensitive IDs, and cap resume text."""
    method: ExtractionMethod
    if kind == "pdf":
        raw_text = await asyncio.to_thread(
            _extract_pdf_sync, file_bytes, max_pdf_pages=settings.max_pdf_pages
        )
        method = "pdfplumber"
        if is_extraction_garbled_or_short(
            raw_text,
            min_chars=settings.min_extracted_chars,
            min_alpha_ratio=settings.min_extracted_alpha_ratio,
        ):
            fallback = multimodal_extractor or DisabledMultimodalExtractor()
            fallback_text = await fallback.extract_pdf(file_bytes)
            if fallback_text and not is_extraction_garbled_or_short(
                fallback_text,
                min_chars=settings.min_extracted_chars,
                min_alpha_ratio=settings.min_extracted_alpha_ratio,
            ):
                raw_text = _normalize_whitespace(fallback_text)
                method = "multimodal"
            else:
                raise ResumeExtractionError(
                    "RESUME_SCANNED_NEEDS_OCR",
                    "This PDF looks like a scanned image or has too little readable text. "
                    "Please export a text-selectable PDF or upload a Word (.docx) resume.",
                )
    else:
        raw_text = await asyncio.to_thread(_extract_docx_sync, file_bytes)
        method = "docx"
        if is_extraction_garbled_or_short(
            raw_text,
            min_chars=settings.min_extracted_chars,
            min_alpha_ratio=settings.min_extracted_alpha_ratio,
        ):
            raise ResumeExtractionError(
                "RESUME_TOO_LITTLE_TEXT",
                "This Word document has too little readable text to extract.",
            )

    masked = mask_sensitive_ids(raw_text)
    capped, truncated = _cap_text(masked, settings.max_extracted_chars)
    return ExtractionResult(text=capped, method=method, truncated=truncated)
