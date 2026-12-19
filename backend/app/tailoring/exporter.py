"""ATS-friendly single-column DOCX and PDF exporter for verified tailored documents.

Guarantees:
- Exports ONLY verified resume / cover letter lines (never `blocked_lines`).
- Single-column flow with real selectable text, zero tables, and zero images.
- Embeds Bitstream Vera Unicode TrueType fonts bundled with `reportlab`.
"""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import docx
import reportlab
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

from app.schemas.tailoring import StructuredResumePublic, VerifiedTailoredLinePublic
from app.tailoring.facts import strip_raw_tech_markers
from app.tailoring.formatter import fix_article_grammar

_PDF_FONT_REGULAR = "GetSwyddVera"
_PDF_FONT_BOLD = "GetSwyddVeraBold"
_PDF_FONT_ITALIC = "GetSwyddVeraItalic"
_PDF_FONT_BOLD_ITALIC = "GetSwyddVeraBoldItalic"

_UNICODE_REPLACEMENTS: dict[str, str] = {
    "\u20b9": "INR ",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "--",
    "\u00a0": " ",
}


@lru_cache(maxsize=1)
def ensure_pdf_unicode_fonts() -> tuple[str, set[int]]:
    """Register bundled Vera TrueType fonts once and return supported codepoints."""
    fonts_dir = Path(reportlab.__file__).resolve().parent / "fonts"
    regular_path = fonts_dir / "Vera.ttf"
    bold_path = fonts_dir / "VeraBd.ttf"
    italic_path = fonts_dir / "VeraIt.ttf"
    bold_italic_path = fonts_dir / "VeraBI.ttf"

    regular_font = TTFont(_PDF_FONT_REGULAR, str(regular_path))
    pdfmetrics.registerFont(regular_font)
    pdfmetrics.registerFont(TTFont(_PDF_FONT_BOLD, str(bold_path)))
    pdfmetrics.registerFont(TTFont(_PDF_FONT_ITALIC, str(italic_path)))
    pdfmetrics.registerFont(TTFont(_PDF_FONT_BOLD_ITALIC, str(bold_italic_path)))
    registerFontFamily(
        _PDF_FONT_REGULAR,
        normal=_PDF_FONT_REGULAR,
        bold=_PDF_FONT_BOLD,
        italic=_PDF_FONT_ITALIC,
        boldItalic=_PDF_FONT_BOLD_ITALIC,
    )
    char_widths = getattr(regular_font.face, "charWidths", {})
    supported_cps = set(char_widths.keys()) if isinstance(char_widths, dict) else set()
    return _PDF_FONT_REGULAR, supported_cps


def sanitize_pdf_text(raw: str) -> str:
    """Clean text and normalize glyphs unsupported by Vera (e.g. INR sign)."""
    _, supported = ensure_pdf_unicode_fonts()
    text = fix_article_grammar(strip_raw_tech_markers(raw or ""))
    for src, dst in _UNICODE_REPLACEMENTS.items():
        text = text.replace(src, dst)
    if not supported:
        return text
    cleaned_chars: list[str] = []
    for ch in text:
        if ch in {"\n", "\r", "\t"} or ord(ch) in supported or 32 <= ord(ch) <= 126:
            cleaned_chars.append(ch)
        else:
            cleaned_chars.append(" ")
    return "".join(cleaned_chars)


def _xml_safe_pdf(raw: str) -> str:
    return xml_escape(sanitize_pdf_text(raw))


def _group_cover_letter_paragraphs(
    body_lines: list[VerifiedTailoredLinePublic],
) -> list[str]:
    """Assemble clean single-column cover letter body paragraphs from verified lines."""
    p1: list[str] = []
    p2: list[str] = []
    extra: list[str] = []
    for idx, ln in enumerate(body_lines):
        txt = fix_article_grammar(strip_raw_tech_markers(ln.text)).strip()
        if not txt:
            continue
        if ln.paragraph == 1 or (ln.paragraph is None and idx == 0):
            p1.append(txt)
        elif ln.paragraph == 2 or (ln.paragraph is None and idx >= 1):
            p2.append(txt)
        else:
            extra.append(txt)
    paragraphs: list[str] = []
    if p1:
        paragraphs.append(" ".join(p1))
    if p2:
        paragraphs.append(" ".join(p2))
    if extra:
        paragraphs.append(" ".join(extra))
    return paragraphs


def render_tailored_resume_docx(structured: StructuredResumePublic) -> bytes:
    """Render StructuredResumePublic to single-column, table-free ATS DOCX bytes."""
    document = docx.Document()
    for section in document.sections:
        section.top_margin = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin = Inches(0.65)
        section.right_margin = Inches(0.65)

    normal_style = document.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10)
    normal_style.font.color.rgb = RGBColor(0x1E, 0x24, 0x2B)

    name_p = document.add_paragraph()
    name_p.paragraph_format.space_before = Pt(0)
    name_p.paragraph_format.space_after = Pt(2)
    name_run = name_p.add_run(structured.full_name)
    name_run.bold = True
    name_run.font.size = Pt(16)

    if structured.contact_line:
        contact_p = document.add_paragraph(structured.contact_line)
        contact_p.paragraph_format.space_before = Pt(0)
        contact_p.paragraph_format.space_after = Pt(8)
        for run in contact_p.runs:
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(0x4B, 0x55, 0x63)

    def _add_section_heading(title: str) -> None:
        hp = document.add_paragraph()
        hp.paragraph_format.space_before = Pt(8)
        hp.paragraph_format.space_after = Pt(3)
        hp.paragraph_format.keep_with_next = True
        hr = hp.add_run(title.upper())
        hr.bold = True
        hr.font.size = Pt(11)
        hr.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    if structured.relevant_skills and structured.relevant_skills.skills:
        _add_section_heading("Relevant Skills for This Role")
        rp = document.add_paragraph(", ".join(structured.relevant_skills.skills))
        rp.paragraph_format.space_before = Pt(0)
        rp.paragraph_format.space_after = Pt(4)

    if structured.summary_lines:
        _add_section_heading("Summary")
        for ln in structured.summary_lines:
            p = document.add_paragraph(fix_article_grammar(strip_raw_tech_markers(ln.text)))
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(3)

    if structured.skill_groups:
        _add_section_heading("Skills")
        for grp in structured.skill_groups:
            sp = document.add_paragraph()
            sp.paragraph_format.space_before = Pt(0)
            sp.paragraph_format.space_after = Pt(2)
            if len(structured.skill_groups) == 1 and grp.category_label == "Skills":
                sp.add_run(", ".join(grp.skills))
            else:
                lbl = sp.add_run(f"{grp.category_label}: ")
                lbl.bold = True
                sp.add_run(", ".join(grp.skills))

    def _render_entries(heading: str, entries: list[object]) -> None:
        if not entries:
            return
        _add_section_heading(heading)
        for entry in (
            structured.experience_entries if heading == "Experience" else structured.project_entries
        ):
            tp = document.add_paragraph()
            tp.paragraph_format.space_before = Pt(4)
            tp.paragraph_format.space_after = Pt(1)
            tp.paragraph_format.keep_with_next = True
            tr = tp.add_run(entry.title_line)
            tr.bold = True
            tr.font.size = Pt(10.5)
            if entry.tech_line:
                tech_p = document.add_paragraph()
                tech_p.paragraph_format.space_before = Pt(0)
                tech_p.paragraph_format.space_after = Pt(2)
                tech_p.paragraph_format.keep_with_next = True
                tech_run = tech_p.add_run(entry.tech_line)
                tech_run.italic = True
                tech_run.font.size = Pt(9.5)
                tech_run.font.color.rgb = RGBColor(0x37, 0x41, 0x51)
            if entry.role_skills_line:
                rs_p = document.add_paragraph()
                rs_p.paragraph_format.space_before = Pt(0)
                rs_p.paragraph_format.space_after = Pt(2)
                rs_p.paragraph_format.keep_with_next = True
                rs_run = rs_p.add_run(entry.role_skills_line)
                rs_run.italic = True
                rs_run.font.size = Pt(9.5)
                rs_run.font.color.rgb = RGBColor(0x37, 0x41, 0x51)
            for b in entry.bullets:
                bp = document.add_paragraph(
                    fix_article_grammar(strip_raw_tech_markers(b.text)),
                    style="List Bullet",
                )
                bp.paragraph_format.space_before = Pt(0)
                bp.paragraph_format.space_after = Pt(2)

    _render_entries("Experience", list(structured.experience_entries))
    _render_entries("Projects", list(structured.project_entries))

    if structured.education_entries:
        _add_section_heading("Education")
        for edu in structured.education_entries:
            ep = document.add_paragraph(edu.text)
            ep.paragraph_format.space_before = Pt(0)
            ep.paragraph_format.space_after = Pt(2)

    if structured.certification_lines:
        _add_section_heading("Certifications")
        for c in structured.certification_lines:
            cp = document.add_paragraph(c.text, style="List Bullet")
            cp.paragraph_format.space_before = Pt(0)
            cp.paragraph_format.space_after = Pt(2)

    if structured.achievement_lines:
        _add_section_heading("Achievements")
        for a in structured.achievement_lines:
            ap = document.add_paragraph(a.text, style="List Bullet")
            ap.paragraph_format.space_before = Pt(0)
            ap.paragraph_format.space_after = Pt(2)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def render_tailored_cover_letter_docx(
    *,
    greeting: str,
    body_lines: list[VerifiedTailoredLinePublic],
    closing: str,
) -> bytes:
    """Render verified tailored cover letter to clean single-column DOCX bytes."""
    document = docx.Document()
    for section in document.sections:
        section.top_margin = Inches(0.85)
        section.bottom_margin = Inches(0.85)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    normal_style = document.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(11)
    normal_style.font.color.rgb = RGBColor(0x1E, 0x24, 0x2B)

    for block in greeting.split("\n\n"):
        if not block.strip():
            continue
        gp = document.add_paragraph(block.strip())
        gp.alignment = WD_ALIGN_PARAGRAPH.LEFT
        gp.paragraph_format.space_before = Pt(0)
        gp.paragraph_format.space_after = Pt(10)

    for para_text in _group_cover_letter_paragraphs(body_lines):
        bp = document.add_paragraph(para_text)
        bp.paragraph_format.space_before = Pt(0)
        bp.paragraph_format.space_after = Pt(10)
        bp.paragraph_format.line_spacing = 1.15

    cp = document.add_paragraph(closing.strip())
    cp.paragraph_format.space_before = Pt(6)
    cp.paragraph_format.space_after = Pt(0)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def render_tailored_resume_pdf(structured: StructuredResumePublic) -> bytes:
    """Render StructuredResumePublic to single-column, selectable Unicode PDF bytes."""
    ensure_pdf_unicode_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
        title=f"{sanitize_pdf_text(structured.full_name)} - Tailored Resume",
        author="GetSwydd",
    )

    base = getSampleStyleSheet()
    name_style = ParagraphStyle(
        "GSName",
        parent=base["Normal"],
        fontName=_PDF_FONT_BOLD,
        fontSize=15,
        leading=18,
        spaceAfter=2,
    )
    contact_style = ParagraphStyle(
        "GSContact",
        parent=base["Normal"],
        fontName=_PDF_FONT_REGULAR,
        fontSize=9,
        leading=12,
        spaceAfter=8,
    )
    heading_style = ParagraphStyle(
        "GSHeading",
        parent=base["Normal"],
        fontName=_PDF_FONT_BOLD,
        fontSize=10.5,
        leading=14,
        spaceBefore=8,
        spaceAfter=3,
        keepWithNext=True,
    )
    entry_title_style = ParagraphStyle(
        "GSEntryTitle",
        parent=base["Normal"],
        fontName=_PDF_FONT_BOLD,
        fontSize=10,
        leading=13,
        spaceBefore=4,
        spaceAfter=1,
        keepWithNext=True,
    )
    tech_style = ParagraphStyle(
        "GSTech",
        parent=base["Normal"],
        fontName=_PDF_FONT_ITALIC,
        fontSize=9,
        leading=12,
        spaceAfter=2,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "GSBody",
        parent=base["Normal"],
        fontName=_PDF_FONT_REGULAR,
        fontSize=9.5,
        leading=13,
        spaceAfter=2.5,
    )
    bullet_style = ParagraphStyle(
        "GSBullet",
        parent=body_style,
        leftIndent=12,
        firstLineIndent=-8,
    )

    story: list[Any] = [Paragraph(_xml_safe_pdf(structured.full_name), name_style)]
    if structured.contact_line:
        story.append(Paragraph(_xml_safe_pdf(structured.contact_line), contact_style))

    def _add_sec(title: str) -> None:
        story.append(Paragraph(_xml_safe_pdf(title.upper()), heading_style))
        story.append(HRFlowable(width="100%", thickness=0.5, spaceBefore=0, spaceAfter=4))

    if structured.relevant_skills and structured.relevant_skills.skills:
        _add_sec("Relevant Skills for This Role")
        story.append(
            Paragraph(_xml_safe_pdf(", ".join(structured.relevant_skills.skills)), body_style)
        )

    if structured.summary_lines:
        _add_sec("Summary")
        for ln in structured.summary_lines:
            story.append(Paragraph(_xml_safe_pdf(ln.text), body_style))

    if structured.skill_groups:
        _add_sec("Skills")
        for grp in structured.skill_groups:
            if len(structured.skill_groups) == 1 and grp.category_label == "Skills":
                story.append(Paragraph(_xml_safe_pdf(", ".join(grp.skills)), body_style))
            else:
                line_html = (
                    f"<b>{_xml_safe_pdf(grp.category_label)}:</b> "
                    f"{_xml_safe_pdf(', '.join(grp.skills))}"
                )
                story.append(Paragraph(line_html, body_style))

    if structured.experience_entries:
        _add_sec("Experience")
        for exp in structured.experience_entries:
            story.append(Paragraph(_xml_safe_pdf(exp.title_line), entry_title_style))
            if exp.tech_line:
                story.append(Paragraph(_xml_safe_pdf(exp.tech_line), tech_style))
            if exp.role_skills_line:
                story.append(Paragraph(_xml_safe_pdf(exp.role_skills_line), tech_style))
            for b in exp.bullets:
                story.append(Paragraph(f"\u2022 {_xml_safe_pdf(b.text)}", bullet_style))

    if structured.project_entries:
        _add_sec("Projects")
        for proj in structured.project_entries:
            story.append(Paragraph(_xml_safe_pdf(proj.title_line), entry_title_style))
            if proj.tech_line:
                story.append(Paragraph(_xml_safe_pdf(proj.tech_line), tech_style))
            if proj.role_skills_line:
                story.append(Paragraph(_xml_safe_pdf(proj.role_skills_line), tech_style))
            for b in proj.bullets:
                story.append(Paragraph(f"\u2022 {_xml_safe_pdf(b.text)}", bullet_style))

    if structured.education_entries:
        _add_sec("Education")
        for edu in structured.education_entries:
            story.append(Paragraph(_xml_safe_pdf(edu.text), body_style))

    if structured.certification_lines:
        _add_sec("Certifications")
        for c in structured.certification_lines:
            story.append(Paragraph(f"\u2022 {_xml_safe_pdf(c.text)}", bullet_style))

    if structured.achievement_lines:
        _add_sec("Achievements")
        for a in structured.achievement_lines:
            story.append(Paragraph(f"\u2022 {_xml_safe_pdf(a.text)}", bullet_style))

    doc.build(story)
    return buf.getvalue()


def render_tailored_cover_letter_pdf(
    *,
    greeting: str,
    body_lines: list[VerifiedTailoredLinePublic],
    closing: str,
) -> bytes:
    """Render verified tailored cover letter to selectable Unicode PDF bytes."""
    ensure_pdf_unicode_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        leftMargin=0.9 * inch,
        rightMargin=0.9 * inch,
        topMargin=0.8 * inch,
        bottomMargin=0.8 * inch,
        title="Tailored Cover Letter",
        author="GetSwydd",
    )

    base = getSampleStyleSheet()
    body_style = ParagraphStyle(
        "GSCLBody",
        parent=base["Normal"],
        fontName=_PDF_FONT_REGULAR,
        fontSize=10.5,
        leading=15,
        spaceAfter=10,
    )

    story: list[Any] = []
    for block in greeting.split("\n\n"):
        if block.strip():
            story.append(Paragraph(_xml_safe_pdf(block.strip()), body_style))

    for para_text in _group_cover_letter_paragraphs(body_lines):
        story.append(Paragraph(_xml_safe_pdf(para_text), body_style))

    story.append(Spacer(1, 6))
    for sig_line in closing.strip().splitlines():
        if sig_line.strip():
            story.append(Paragraph(_xml_safe_pdf(sig_line.strip()), body_style))
        else:
            story.append(Spacer(1, 8))

    doc.build(story)
    return buf.getvalue()
