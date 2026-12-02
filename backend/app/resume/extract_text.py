"""PDF (pdfplumber) and DOCX (python-docx) text and hyperlink extraction."""

import asyncio
import base64
import io
import json
import re
import subprocess
import sys
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit
from weakref import WeakKeyDictionary
from xml.etree import ElementTree

import docx
import pdfplumber
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfminer.pdfparser import PDFSyntaxError
from pdfminer.psparser import PSEOF
from pdfplumber.utils.exceptions import PdfminerException

from app.core.config import Settings
from app.core.errors import PrivacyGateError
from app.llm.privacy import LLMPrivacyContext
from app.resume.pii_mask import mask_sensitive_ids

ExtractionMethod = Literal["pdfplumber", "docx", "multimodal"]

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]+")
_ALLOWED_LINK_SCHEMES = frozenset({"http", "https"})

_CONTACT_HOSTS = frozenset(
    {
        "linkedin.com",
        "lnkd.in",
        "twitter.com",
        "x.com",
        "instagram.com",
        "facebook.com",
        "t.me",
        "telegram.me",
        "wa.me",
        "whatsapp.com",
        "linktr.ee",
        "bio.link",
        "beacons.ai",
    }
)
_PROJECT_HOSTS = frozenset(
    {
        "github.com",
        "gitlab.com",
        "bitbucket.org",
        "leetcode.com",
        "codeforces.com",
        "codechef.com",
        "kaggle.com",
        "huggingface.co",
        "arxiv.org",
        "pypi.org",
        "npmjs.com",
    }
)
_CONTACT_LABELS = frozenset(
    {
        "linkedin",
        "personal site",
        "personal website",
        "website",
        "homepage",
        "home page",
        "blog",
        "contact",
        "twitter",
        "x",
        "instagram",
    }
)
_PROJECT_DEMO_LABELS = frozenset(
    {
        "live demo",
        "demo",
        "live",
        "live app",
        "deployed",
        "project",
        "source",
        "source code",
        "code",
        "repo",
        "repository",
        "paper",
        "docs",
        "documentation",
    }
)


class ResumeExtractionError(Exception):
    """Domain error raised with standardized error_code during extraction."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


@dataclass(frozen=True)
class ExtractedHyperlink:
    """Normalized HTTP/HTTPS hyperlink paired with its visible label and contact flag."""

    url: str
    label: str | None = None
    is_contact: bool = False


@dataclass(frozen=True)
class ExtractionResult:
    """Normalized extracted resume text, metadata, and sanitized embedded hyperlinks."""

    text: str
    method: ExtractionMethod
    truncated: bool = False
    links: tuple[ExtractedHyperlink, ...] = ()


class MultimodalExtractor(Protocol):
    """Fallback interface for OCR/multimodal PDF extraction (wired to Gemini in M3)."""

    async def extract_pdf(
        self,
        pdf_bytes: bytes,
        *,
        privacy_ctx: LLMPrivacyContext,
    ) -> str | None:
        """Extract plain text from scanned/image PDFs, or return None if unavailable."""
        ...


class DisabledMultimodalExtractor:
    """Default M2 extractor returning None until M3 enables Gemini multimodal fallback."""

    async def extract_pdf(
        self,
        pdf_bytes: bytes,
        *,
        privacy_ctx: LLMPrivacyContext,
    ) -> str | None:
        """Signal that live multimodal extraction is disabled."""
        del pdf_bytes, privacy_ctx
        return None


def exclude_contact_links(links: Sequence[ExtractedHyperlink]) -> list[ExtractedHyperlink]:
    """Return only non-contact project/evidence links safe for matching and ranking prompts."""
    return [link for link in links if not link.is_contact]


def normalize_http_url(raw_url: str | bytes | None, *, max_chars: int = 300) -> str | None:
    """Validate an http/https URI, enforce max length, and reject unsafe or mailto schemes."""
    if raw_url is None:
        return None
    text = raw_url.decode("utf-8", errors="ignore") if isinstance(raw_url, bytes) else str(raw_url)
    cleaned = _CONTROL_CHAR_RE.sub("", text).strip()
    if not cleaned:
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_LINK_SCHEMES or not parsed.netloc:
        return None
    normalized = urlunsplit(
        (scheme, parsed.netloc, parsed.path, parsed.query, parsed.fragment)
    )
    if len(normalized) > max_chars:
        return None
    return normalized


def is_contact_link(url: str, label: str | None = None) -> bool:
    """Classify LinkedIn, personal websites, and social URLs as contact data."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host in _CONTACT_HOSTS or host.endswith(".linkedin.com"):
        return True

    norm_label = re.sub(r"\s+", " ", (label or "").strip().lower())
    if (
        norm_label in _CONTACT_LABELS
        or "linkedin" in norm_label
        or "personal site" in norm_label
        or "personal website" in norm_label
    ):
        return True

    if host in _PROJECT_HOSTS or norm_label in _PROJECT_DEMO_LABELS:
        return False

    # Bare root personal domains (e.g. https://aarav.dev or "Portfolio") act as personal sites
    is_root_path = parsed.path in {"", "/"} and not parsed.query
    return bool(
        is_root_path and ("portfolio" in norm_label or not norm_label or norm_label in host)
    )


def _sanitize_label(label: str | None) -> str | None:
    if not label:
        return None
    cleaned = mask_sensitive_ids(re.sub(r"\s+", " ", label).strip())
    return cleaned[:160] if cleaned else None


def _collect_unique_links(
    raw_items: Sequence[tuple[str | None, str | bytes | None]],
    *,
    max_links: int,
    max_link_chars: int,
) -> tuple[list[ExtractedHyperlink], set[str]]:
    links: list[ExtractedHyperlink] = []
    seen_urls: set[str] = set()
    for raw_label, raw_uri in raw_items:
        url = normalize_http_url(raw_uri, max_chars=max_link_chars)
        if url is None or url in seen_urls:
            continue
        if len(links) >= max_links:
            continue
        seen_urls.add(url)
        label = _sanitize_label(raw_label)
        links.append(
            ExtractedHyperlink(
                url=url,
                label=label,
                is_contact=is_contact_link(url, label),
            )
        )
    return links, seen_urls


def _should_append_inline_url(label: str | None, url: str) -> bool:
    if not label:
        return False
    norm_label = re.sub(r"\s+", " ", label).strip().rstrip("/").lower()
    norm_url = url.strip().rstrip("/").lower()
    stripped_url = re.sub(r"^https?://", "", norm_url)
    return norm_url not in norm_label and stripped_url not in norm_label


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


def compute_alpha_ratio(text: str) -> float:
    """Compute alphabetic ratio over non-whitespace characters for quality calibration."""
    non_ws = [ch for ch in text if not ch.isspace()]
    if not non_ws:
        return 0.0
    alpha_count = sum(1 for ch in non_ws if ch.isalpha())
    return alpha_count / len(non_ws)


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
    return compute_alpha_ratio(text) < min_alpha_ratio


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


def _match_annot_label(annot: dict[str, Any], words: list[dict[str, Any]]) -> str | None:
    ax0 = float(annot.get("x0", 0.0)) - 2.0
    ax1 = float(annot.get("x1", 0.0)) + 2.0
    atop = float(annot.get("top", 0.0)) - 2.0
    abottom = float(annot.get("bottom", 0.0)) + 2.0
    matched: list[dict[str, Any]] = []
    for word in words:
        cx = (float(word["x0"]) + float(word["x1"])) / 2.0
        cy = (float(word["top"]) + float(word["bottom"])) / 2.0
        if ax0 <= cx <= ax1 and atop <= cy <= abottom:
            matched.append(word)
    if not matched:
        return None
    matched.sort(key=lambda item: (round(float(item["top"]) / 3.0), float(item["x0"])))
    joined = " ".join(str(w["text"]).strip() for w in matched if str(w["text"]).strip())
    return joined or None


def _annotate_text_with_links(
    masked_text: str,
    placements: Sequence[tuple[str | None, str | bytes | None]],
    *,
    accepted_urls: set[str],
    max_link_chars: int,
) -> str:
    if not masked_text or not placements:
        return masked_text
    result_parts: list[str] = []
    cursor = 0
    for raw_label, raw_uri in placements:
        url = normalize_http_url(raw_uri, max_chars=max_link_chars)
        label = _sanitize_label(raw_label)
        if url is None or url not in accepted_urls or not label:
            continue
        if not _should_append_inline_url(label, url):
            continue
        tokens = [re.escape(tok) for tok in label.split()]
        if not tokens:
            continue
        pattern = re.compile(r"\s+".join(tokens))
        match = pattern.search(masked_text, cursor)
        if match is None:
            continue
        result_parts.append(masked_text[cursor : match.end()])
        result_parts.append(f" ({url})")
        cursor = match.end()
    result_parts.append(masked_text[cursor:])
    return "".join(result_parts)


def _extract_pdf_region_text(target: Any, *, allow_tables: bool) -> str:
    text = target.extract_text() or ""
    if text.strip():
        return str(text)
    if not allow_tables:
        return ""
    tables = target.extract_tables() or []
    table_lines: list[str] = []
    for table in tables:
        for row in table:
            cells = [str(cell).strip() for cell in row if cell and str(cell).strip()]
            if cells:
                table_lines.append(" | ".join(cells))
    return "\n".join(table_lines)


def _extract_pdf_sync(
    pdf_bytes: bytes,
    *,
    max_pdf_pages: int,
    max_links: int,
    max_link_chars: int,
) -> tuple[str, str, tuple[ExtractedHyperlink, ...]]:
    region_records: list[tuple[str, list[tuple[str | None, str | bytes | None]]]] = []
    raw_link_items: list[tuple[str | None, str | bytes | None]] = []

    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            if len(pdf.pages) > max_pdf_pages:
                raise ResumeExtractionError(
                    "RESUME_TOO_MANY_PAGES",
                    f"Resume PDFs are limited to {max_pdf_pages} pages (found {len(pdf.pages)}).",
                )
            for page in pdf.pages:
                words = page.extract_words(keep_blank_chars=False, use_text_flow=False) or []
                annots = sorted(
                    list(page.hyperlinks or []),
                    key=lambda item: (float(item.get("top", 0.0)), float(item.get("x0", 0.0))),
                )
                width = float(page.width or 0)
                if width > 0 and len(words) >= 20 and not (page.extract_tables() or []):
                    midpoint = width * 0.5
                    if _has_true_vertical_gutter(words, midpoint):
                        left_words = [
                            w for w in words if (float(w["x0"]) + float(w["x1"])) / 2.0 <= midpoint
                        ]
                        right_words = [
                            w for w in words if (float(w["x0"]) + float(w["x1"])) / 2.0 > midpoint
                        ]
                        left_annots = [
                            a
                            for a in annots
                            if (float(a.get("x0", 0.0)) + float(a.get("x1", 0.0))) / 2.0 <= midpoint
                        ]
                        right_annots = [
                            a
                            for a in annots
                            if (float(a.get("x0", 0.0)) + float(a.get("x1", 0.0))) / 2.0 > midpoint
                        ]
                        left_text = _extract_pdf_region_text(
                            page.crop((0, 0, midpoint, page.height)), allow_tables=False
                        )
                        right_text = _extract_pdf_region_text(
                            page.crop((midpoint, 0, width, page.height)), allow_tables=False
                        )
                        for reg_text, reg_annots, reg_words in (
                            (left_text, left_annots, left_words),
                            (right_text, right_annots, right_words),
                        ):
                            placements = [
                                (_match_annot_label(a, reg_words), a.get("uri"))
                                for a in reg_annots
                            ]
                            raw_link_items.extend(placements)
                            if reg_text.strip():
                                region_records.append((reg_text, placements))
                        continue

                page_text = _extract_pdf_region_text(page, allow_tables=True)
                placements = [(_match_annot_label(a, words), a.get("uri")) for a in annots]
                raw_link_items.extend(placements)
                if page_text.strip():
                    region_records.append((page_text, placements))
    except ResumeExtractionError:
        raise
    except Exception as exc:  # noqa: BLE001 - pdfplumber wraps pdfminer errors dynamically
        raise _unwrap_pdf_exception(exc) from exc

    plain_text = _normalize_whitespace(
        "\n\n".join(text for text, _ in region_records if text.strip())
    )
    links, accepted_urls = _collect_unique_links(
        raw_link_items, max_links=max_links, max_link_chars=max_link_chars
    )
    decorated_chunks: list[str] = []
    for raw_chunk, placements in region_records:
        masked_chunk = mask_sensitive_ids(raw_chunk)
        annotated = _annotate_text_with_links(
            masked_chunk,
            placements,
            accepted_urls=accepted_urls,
            max_link_chars=max_link_chars,
        )
        if annotated.strip():
            decorated_chunks.append(annotated)
    decorated_text = _normalize_whitespace("\n\n".join(decorated_chunks))
    return plain_text, decorated_text, tuple(links)


_DocxSegment = tuple[str, str | None]


def _extract_xml_run_text(element: Any) -> str:
    parts: list[str] = []
    tag = element.tag
    if tag == qn("w:del") or tag == qn("w:delText"):
        return ""
    if tag == qn("w:t") and element.text:
        parts.append(element.text)
    elif tag == qn("w:tab"):
        parts.append(" ")
    elif tag in {qn("w:br"), qn("w:cr")}:
        parts.append("\n")
    for child in element:
        parts.append(_extract_xml_run_text(child))
    return "".join(parts)


def _walk_docx_element(element: Any, rels: dict[str, Any], out: list[_DocxSegment]) -> None:
    tag = element.tag
    if tag in {qn("w:del"), qn("w:delText")}:
        return
    if tag == qn("w:hyperlink"):
        anchor_text = "".join(_extract_xml_run_text(child) for child in element)
        r_id = element.get(qn("r:id"))
        rel = rels.get(r_id) if r_id else None
        if rel is not None and rel.is_external and rel.reltype == RT.HYPERLINK:
            if anchor_text:
                out.append((anchor_text, str(rel.target_ref)))
            else:
                out.append(("", str(rel.target_ref)))
            return
        if anchor_text:
            out.append((anchor_text, None))
        return
    if tag == qn("w:r"):
        run_text = _extract_xml_run_text(element)
        if run_text:
            out.append((run_text, None))
        return
    for child in element:
        _walk_docx_element(child, rels, out)


def _collect_docx_paragraph_segments(paragraph: Paragraph) -> list[_DocxSegment]:
    segments: list[_DocxSegment] = []
    rels = getattr(paragraph.part, "rels", {})
    _walk_docx_element(paragraph._element, rels, segments)
    return segments


def _segments_plain_text(segments: Sequence[_DocxSegment]) -> str:
    return "".join(text for text, _ in segments).strip()


def _extract_docx_table_segment_lines(table: Table) -> list[list[_DocxSegment]]:
    lines: list[list[_DocxSegment]] = []
    for row in table.rows:
        row_segments: list[_DocxSegment] = []
        cell_count = 0
        for cell in row.cells:
            cell_segments: list[_DocxSegment] = []
            for idx, p in enumerate(cell.paragraphs):
                p_segs = _collect_docx_paragraph_segments(p)
                if _segments_plain_text(p_segs):
                    if idx > 0 and cell_segments:
                        cell_segments.append((" ", None))
                    cell_segments.extend(p_segs)
            if _segments_plain_text(cell_segments):
                if cell_count > 0:
                    row_segments.append((" | ", None))
                row_segments.extend(cell_segments)
                cell_count += 1
        if _segments_plain_text(row_segments):
            lines.append(row_segments)
    return lines


def _collect_docx_container_lines(container: Any) -> list[list[_DocxSegment]]:
    if container is None:
        return []
    collected: list[list[_DocxSegment]] = []
    for p in container.paragraphs:
        segs = _collect_docx_paragraph_segments(p)
        if _segments_plain_text(segs):
            collected.append(segs)
    for table in container.tables:
        collected.extend(_extract_docx_table_segment_lines(table))
    return collected


def _dedupe_consecutive_segment_lines(lines: list[list[_DocxSegment]]) -> list[list[_DocxSegment]]:
    deduped: list[list[_DocxSegment]] = []
    prev_plain: str | None = None
    for segs in lines:
        plain = _segments_plain_text(segs)
        if prev_plain != plain:
            deduped.append(segs)
            prev_plain = plain
    return deduped


def _extract_docx_sync(
    docx_bytes: bytes,
    *,
    max_links: int,
    max_link_chars: int,
) -> tuple[str, str, tuple[ExtractedHyperlink, ...]]:
    try:
        doc = docx.Document(io.BytesIO(docx_bytes))
    except Exception as exc:  # noqa: BLE001
        raise ResumeExtractionError(
            "RESUME_CORRUPT",
            "We couldn't open this DOCX file. Please re-save as .docx and try again.",
        ) from exc

    header_lines: list[list[_DocxSegment]] = []
    for idx, section in enumerate(doc.sections):
        if idx == 0 or not section.header.is_linked_to_previous:
            header_lines.extend(_collect_docx_container_lines(section.header))
        if idx == 0 or not section.first_page_header.is_linked_to_previous:
            header_lines.extend(_collect_docx_container_lines(section.first_page_header))

    body_lines: list[list[_DocxSegment]] = []
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            segs = _collect_docx_paragraph_segments(block)
            if _segments_plain_text(segs):
                body_lines.append(segs)
        elif isinstance(block, Table):
            body_lines.extend(_extract_docx_table_segment_lines(block))

    footer_lines: list[list[_DocxSegment]] = []
    for idx, section in enumerate(doc.sections):
        if idx == 0 or not section.footer.is_linked_to_previous:
            footer_lines.extend(_collect_docx_container_lines(section.footer))
        if idx == 0 or not section.first_page_footer.is_linked_to_previous:
            footer_lines.extend(_collect_docx_container_lines(section.first_page_footer))

    # Collapse consecutive duplicates ONLY in headers/footers; preserve repeated body lines
    all_lines = (
        _dedupe_consecutive_segment_lines(header_lines)
        + body_lines
        + _dedupe_consecutive_segment_lines(footer_lines)
    )

    raw_link_items: list[tuple[str | None, str | bytes | None]] = [
        (text.strip() or None, uri)
        for segs in all_lines
        for text, uri in segs
        if uri is not None
    ]
    links, accepted_urls = _collect_unique_links(
        raw_link_items, max_links=max_links, max_link_chars=max_link_chars
    )

    plain_lines = [_segments_plain_text(segs) for segs in all_lines]
    plain_text = _normalize_whitespace("\n".join(plain_lines))

    decorated_lines: list[str] = []
    for segs in all_lines:
        rendered_parts: list[str] = []
        for text, uri in segs:
            if uri is None:
                rendered_parts.append(mask_sensitive_ids(text))
                continue
            masked_label = mask_sensitive_ids(text)
            url = normalize_http_url(uri, max_chars=max_link_chars)
            if (
                url is not None
                and url in accepted_urls
                and _should_append_inline_url(masked_label, url)
            ):
                rendered_parts.append(f"{masked_label} ({url})")
            else:
                rendered_parts.append(masked_label)
        joined = "".join(rendered_parts).strip()
        if joined:
            decorated_lines.append(joined)
    decorated_text = _normalize_whitespace("\n".join(decorated_lines))
    return plain_text, decorated_text, tuple(links)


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


_SUBPROC_MODULE = "app.resume._extract_subproc"
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_LOOP_SEMAPHORES: WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]] = (
    WeakKeyDictionary()
)


def _get_extraction_semaphore(max_workers: int) -> asyncio.Semaphore:
    limit = max(1, max_workers)
    loop = asyncio.get_running_loop()
    cached = _LOOP_SEMAPHORES.get(loop)
    if cached is not None and cached[0] == limit:
        return cached[1]
    sem = asyncio.Semaphore(limit)
    _LOOP_SEMAPHORES[loop] = (limit, sem)
    return sem


def _invoke_extraction_subproc_sync(
    *,
    kind: Literal["pdf", "docx"],
    file_bytes: bytes,
    max_pdf_pages: int,
    max_links: int,
    max_link_chars: int,
    timeout_seconds: float,
    module_name: str = _SUBPROC_MODULE,
) -> tuple[str, str, tuple[ExtractedHyperlink, ...]]:
    payload = json.dumps(
        {
            "kind": kind,
            "b64": base64.b64encode(file_bytes).decode("ascii"),
            "max_pdf_pages": max_pdf_pages,
            "max_links": max_links,
            "max_link_chars": max_link_chars,
        }
    ).encode("utf-8")

    proc = subprocess.Popen(
        [sys.executable, "-m", module_name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(_BACKEND_ROOT),
    )
    try:
        stdout_bytes, _stderr_bytes = proc.communicate(input=payload, timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.communicate()
        raise ResumeExtractionError(
            "RESUME_EXTRACTION_TIMEOUT",
            "Text extraction timed out. Click Re-parse or upload a simpler PDF.",
        ) from exc
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
        raise
    finally:
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None and not pipe.closed:
                pipe.close()

    if proc.returncode != 0:
        raise ResumeExtractionError(
            "RESUME_EXTRACT_ERROR",
            "We could not read this file cleanly. Please export a fresh copy and try again.",
        )

    parsed: dict[str, Any] = json.loads(stdout_bytes.decode("utf-8"))
    if not parsed.get("ok"):
        raise ResumeExtractionError(
            str(parsed.get("error_code") or "RESUME_EXTRACT_ERROR"),
            str(parsed.get("message") or "Could not extract text from this file."),
        )
    links = tuple(
        ExtractedHyperlink(
            url=str(item["url"]),
            label=item.get("label"),
            is_contact=bool(item.get("is_contact", False)),
        )
        for item in parsed.get("links", [])
    )
    return str(parsed["plain_text"]), str(parsed["decorated_text"]), links


async def extract_resume_text(
    file_bytes: bytes,
    *,
    kind: Literal["pdf", "docx"],
    settings: Settings,
    multimodal_extractor: MultimodalExtractor | None = None,
    privacy_ctx: LLMPrivacyContext | None = None,
) -> ExtractionResult:
    """Extract, validate, mask sensitive IDs, extract safe links, and cap resume text."""
    effective_privacy = privacy_ctx or LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False)
    sem = _get_extraction_semaphore(settings.extraction_max_workers)
    async with sem:
        plain_text, decorated_text, links = await asyncio.to_thread(
            _invoke_extraction_subproc_sync,
            kind=kind,
            file_bytes=file_bytes,
            max_pdf_pages=settings.max_pdf_pages,
            max_links=settings.max_extracted_links,
            max_link_chars=settings.max_extracted_link_chars,
            timeout_seconds=settings.resume_local_extract_timeout_seconds,
        )

    method: ExtractionMethod
    if kind == "pdf":
        method = "pdfplumber"
        if is_extraction_garbled_or_short(
            plain_text,
            min_chars=settings.min_extracted_chars,
            min_alpha_ratio=settings.min_extracted_alpha_ratio,
        ):
            fallback = multimodal_extractor or DisabledMultimodalExtractor()
            try:
                fallback_text = await asyncio.wait_for(
                    fallback.extract_pdf(file_bytes, privacy_ctx=effective_privacy),
                    timeout=settings.resume_multimodal_timeout_seconds,
                )
            except TimeoutError as exc:
                raise ResumeExtractionError(
                    "RESUME_OCR_TIMEOUT",
                    "Scanned-PDF OCR timed out. Please export a text-selectable PDF or DOCX.",
                ) from exc
            except PrivacyGateError as exc:
                raise ResumeExtractionError(
                    "RESUME_SCANNED_NEEDS_OCR",
                    "This PDF looks like a scanned image, and OCR fallback is disabled for "
                    "non-owner resumes on the free Gemini tier. "
                    "Please export a text-selectable PDF or DOCX.",
                ) from exc
            if fallback_text and not is_extraction_garbled_or_short(
                fallback_text,
                min_chars=settings.min_extracted_chars,
                min_alpha_ratio=settings.min_extracted_alpha_ratio,
            ):
                decorated_text = mask_sensitive_ids(_normalize_whitespace(fallback_text))
                method = "multimodal"
            else:
                raise ResumeExtractionError(
                    "RESUME_SCANNED_NEEDS_OCR",
                    "This PDF looks like a scanned image or has too little readable text. "
                    "Please export a text-selectable PDF or upload a Word (.docx) resume.",
                )
    else:
        method = "docx"
        if is_extraction_garbled_or_short(
            plain_text,
            min_chars=settings.min_extracted_chars,
            min_alpha_ratio=settings.min_extracted_alpha_ratio,
        ):
            raise ResumeExtractionError(
                "RESUME_TOO_LITTLE_TEXT",
                "This Word document has too little readable text to extract.",
            )

    capped, truncated = _cap_text(decorated_text, settings.max_extracted_chars)
    return ExtractionResult(text=capped, method=method, truncated=truncated, links=links)
