"""Test-time synthetic PDF/DOCX fixture generators (no committed binaries)."""

import argparse
import io
import zipfile
from pathlib import Path

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle


def build_single_column_pdf() -> bytes:
    """Build a realistic single-column Indian B.Tech student resume PDF."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    lines = [
        "AARAV SHARMA",
        "Bengaluru, India | aarav.sharma@example.edu | +91 98765 43210",
        "GitHub: github.com/aarav-sharma | LinkedIn: linkedin.com/in/aaravsharma",
        "",
        "EDUCATION",
        "National Institute of Technology Karnataka (NITK Surathkal)",
        "B.Tech in Computer Science and Engineering (2023 - 2027) | CGPA: 8.94/10",
        "",
        "EXPERIENCE",
        "Backend Engineering Intern - KaveriPay (May 2025 - Jul 2025)",
        "- Built FastAPI REST endpoints for UPI reconciliation with PostgreSQL and Redis.",
        "- Improved async worker throughput by 34% and added pytest integration coverage.",
        "",
        "PROJECTS",
        "Campus Mess & Hostel Feedback Portal",
        "- Full-stack TypeScript, Next.js 16, Python, FastAPI, PostgreSQL, Docker Compose.",
        "",
        "SKILLS",
        "Python, TypeScript, FastAPI, Next.js, PostgreSQL, Docker, Git, SQL, REST APIs",
    ]
    y = 750
    for line in lines:
        c.drawString(56, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


def build_two_column_pdf() -> bytes:
    """Build a two-column resume PDF so column ordering is explicitly tested."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    left_lines = [
        "CONTACT",
        "Rohan Kulkarni",
        "Pune, Maharashtra",
        "rohan@college.edu.in",
        "",
        "SKILLS",
        "Python 3.13",
        "FastAPI & Pydantic",
        "PostgreSQL pgvector",
        "TypeScript & React",
        "Docker Compose",
        "",
        "ACHIEVEMENTS",
        "SIH Finalist 2025",
        "Dean Merit List",
    ]
    right_lines = [
        "SUMMARY",
        "Final-year Computer Science student focused on backend",
        "systems, distributed queues, and API reliability.",
        "",
        "EXPERIENCE",
        "Software Intern - NimblyAPI (2025)",
        "Designed rate-limited webhook workers and OpenAPI schemas.",
        "Maintained 99.9% uptime across three staging microservices.",
        "",
        "PROJECTS",
        "Distributed Job Tracker with async psycopg and HNSW search.",
        "Implemented structured observability logs and health probes.",
    ]
    y = 740
    for line in left_lines:
        c.drawString(48, y, line)
        y -= 20
    y = 740
    for line in right_lines:
        c.drawString(330, y, line)
        y -= 20
    c.showPage()
    c.save()
    return buf.getvalue()


def build_table_pdf() -> bytes:
    """Build a PDF containing an explicit ReportLab Table plus body text."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.drawString(56, 748, "MEERA NAIR - ACADEMIC & INTERNSHIP RECORD")
    c.drawString(
        56,
        724,
        "Backend developer experienced in Python, FastAPI, PostgreSQL, React, and Playwright.",
    )
    table = Table(
        [
            ["Semester / Term", "Organization / Course", "Key Focus"],
            ["Summer 2025", "KaveriPay Systems", "Async Python pipelines & SQL optimization"],
            ["Spring 2025", "NITK Systems Lab", "Operating systems & network sockets"],
            ["Fall 2024", "Campus Placement Cell", "Automated schedule portal with Next.js"],
        ],
        colWidths=[130, 170, 220],
    )
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 10),
            ]
        )
    )
    table.wrapOn(c, 500, 300)
    table.drawOn(c, 56, 590)
    c.drawString(
        56,
        540,
        "Additional coursework: Database Management Systems, Computer Networks, Cloud Computing.",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def build_scanned_image_pdf() -> bytes:
    """Build a PDF containing only a rasterized PNG image (zero selectable text)."""
    img = Image.new("RGB", (600, 800), color="white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, 560, 760), outline="black", width=3)
    draw.text((80, 90), "SCANNED RESUME IMAGE ONLY", fill="black")
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")
    img_buf.seek(0)

    pdf_buf = io.BytesIO()
    c = canvas.Canvas(pdf_buf, pagesize=letter)
    c.drawImage(ImageReader(img_buf), 40, 80, width=520, height=660)
    c.showPage()
    c.save()
    return pdf_buf.getvalue()


def build_encrypted_pdf(password: str = "SecretResume123") -> bytes:
    """Build a password-protected PDF using StandardEncryption."""
    buf = io.BytesIO()
    enc = StandardEncryption(userPassword=password, ownerPassword=password, canPrint=1, canCopy=0)
    c = canvas.Canvas(buf, pagesize=letter, encrypt=enc)
    c.drawString(72, 720, "Protected resume content that requires a user password.")
    c.showPage()
    c.save()
    return buf.getvalue()


def build_multipage_pdf(page_count: int = 12) -> bytes:
    """Build a multi-page PDF exceeding max_pdf_pages."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for page_idx in range(1, page_count + 1):
        c.drawString(56, 740, f"Curriculum Vitae Page {page_idx}")
        c.drawString(
            56,
            715,
            "Software engineering student experienced with Python, FastAPI, SQL, and React.",
        )
        c.showPage()
    c.save()
    return buf.getvalue()


def build_long_text_pdf(char_target: int = 60_000) -> bytes:
    """Build a multi-page PDF whose extracted text exceeds MAX_EXTRACTED_CHARS."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    chunk = (
        "Python FastAPI PostgreSQL NextJS TypeScript microservices backend engineering. "
    )
    written = 0
    while written < char_target:
        y = 750
        while y > 60 and written < char_target:
            c.drawString(48, y, chunk)
            written += len(chunk) + 1
            y -= 14
        c.showPage()
    c.save()
    return buf.getvalue()


def build_corrupt_pdf() -> bytes:
    """Return bytes passing %PDF- magic check but failing PDF structural parsing."""
    return b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Broken >>\n%%NOT-A-VALID-TRAILER"


def build_fake_pdf_from_text() -> bytes:
    """Return plain text disguised with a .pdf filename (fails %PDF- magic bytes)."""
    return b"Plain text resume content disguised as a PDF file."


def build_pdf_from_text_lines(lines: list[str]) -> bytes:
    """Render arbitrary multi-line text onto a multi-page selectable ReportLab PDF."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 756
    for raw_line in lines:
        c.drawString(52, y, raw_line[:110])
        y -= 16
        if y < 56:
            c.showPage()
            y = 756
    c.showPage()
    c.save()
    return buf.getvalue()


def build_docx_with_header_and_table() -> bytes:
    """Build a realistic DOCX with contact info in header, body paragraphs, and a skills table."""
    document = docx.Document()
    header = document.sections[0].header
    header.paragraphs[0].text = "PRIYA VERMA | priya.verma@example.edu | github.com/priyaverma"

    document.add_heading("Priya Verma — Software Engineering Student", level=1)
    document.add_paragraph(
        "B.Tech Computer Science graduate candidate skilled in Python, FastAPI, PostgreSQL, "
        "Next.js, TypeScript, and automated testing."
    )
    document.add_paragraph(
        "Built an open-source placement calendar tracker serving 1,200 campus students "
        "with email reminders and SQLite/PostgreSQL persistence."
    )
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Languages"
    table.cell(0, 1).text = "Python, TypeScript, SQL"
    table.cell(1, 0).text = "Frameworks"
    table.cell(1, 1).text = "FastAPI, Next.js, Playwright"
    footer = document.sections[0].footer
    footer.paragraphs[0].text = "Bengaluru, India"

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def build_fake_docx_zip() -> bytes:
    """Build a valid PK zip archive missing [Content_Types].xml and word/document.xml."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "Not a real Word document")
    return buf.getvalue()


def _append_docx_hyperlink(paragraph: Paragraph, label: str, url: str) -> None:
    """Append an external hyperlink element to a python-docx paragraph."""
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = label
    run.append(text)
    hyperlink.append(run)
    paragraph._element.append(hyperlink)


def build_pdf_with_links() -> bytes:
    """Build a resume PDF with clickable GitHub/Demo/LinkedIn links and unsafe URIs."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.drawString(56, 750, "AARAV SHARMA")
    c.drawString(56, 732, "Bengaluru, India | LinkedIn | Personal Site | Mail")
    c.linkURL("https://linkedin.com/in/aaravsharma", (142, 728, 195, 744), relative=0)
    c.linkURL("https://aaravsharma.dev", (200, 728, 275, 744), relative=0)
    c.linkURL("mailto:aarav.sharma@example.edu", (280, 728, 315, 744), relative=0)

    c.drawString(56, 704, "EDUCATION")
    c.drawString(
        56,
        686,
        "B.Tech Computer Science at NITK Surathkal (2023 - 2027), "
        "CGPA 8.94/10, Systems & Databases.",
    )
    c.drawString(56, 658, "PROJECTS")
    c.drawString(56, 640, "KaveriPay UPI Reconciler - GitHub | Live Demo")
    c.linkURL("https://github.com/aarav-sharma/kaveri-upi", (195, 636, 240, 652), relative=0)
    c.linkURL("https://kaveri-demo.vercel.app", (245, 636, 305, 652), relative=0)

    c.drawString(56, 620, "CampusBus Tracker - GitHub | Unsafe")
    c.linkURL("https://github.com/aarav-sharma/campusbus", (168, 616, 212, 632), relative=0)
    c.linkURL("javascript:alert(1)", (217, 616, 265, 632), relative=0)

    c.drawString(
        56,
        590,
        "Built high-throughput FastAPI endpoints, PostgreSQL pgvector indexing, "
        "and React dashboards.",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def build_pdf_with_many_links(link_count: int = 35, *, sparse_text: bool = False) -> bytes:
    """Build a PDF with >30 hyperlinks (including duplicates) to verify caps and alpha checks."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 750
    if sparse_text:
        c.drawString(56, y, "Hi")
        y -= 20
    else:
        c.drawString(
            56,
            y,
            "Experienced Python FastAPI backend software developer with SQL, Docker, Redis, React, "
            "TypeScript, automated testing, and distributed systems project portfolio links below.",
        )
        y -= 24

    for idx in range(link_count):
        label = f"Repo{idx}"
        c.drawString(56, y, label)
        c.linkURL(f"https://github.com/aarav/project-{idx}", (54, y - 4, 120, y + 12), relative=0)
        y -= 18
        if y < 60:
            c.showPage()
            y = 750
    c.showPage()
    c.save()
    return buf.getvalue()


def build_docx_with_links() -> bytes:
    """Build a DOCX with hyperlinks in header, body, table, footer, plus duplicate body lines."""
    document = docx.Document()
    document.add_section()

    # Repeated header across two sections -> consecutive identical header lines must collapse
    for sec in document.sections:
        hdr_p = sec.header.paragraphs[0]
        hdr_p.text = "PRIYA VERMA | "
        _append_docx_hyperlink(hdr_p, "LinkedIn", "https://linkedin.com/in/priyaverma")

        ftr_p = sec.footer.paragraphs[0]
        ftr_p.text = "Bengaluru | "
        _append_docx_hyperlink(ftr_p, "Personal Site", "https://priyaverma.dev")

    document.add_heading("Priya Verma — Backend Software Student", level=1)
    # Intentionally repeated consecutive body lines (Requirement 7: must NOT collapse!)
    document.add_paragraph("Developed production REST APIs using Python and FastAPI.")
    document.add_paragraph("Developed production REST APIs using Python and FastAPI.")

    proj_p = document.add_paragraph("Placement Tracker — ")
    _append_docx_hyperlink(proj_p, "GitHub", "https://github.com/priya/placement-cal")
    proj_p.add_run(" | ")
    _append_docx_hyperlink(proj_p, "Live Demo", "https://placement-cal.example.com")
    proj_p.add_run(" | ")
    _append_docx_hyperlink(proj_p, "Mail", "mailto:priya@example.edu")
    proj_p.add_run(" | ")
    _append_docx_hyperlink(proj_p, "BadScript", "javascript:alert(1)")
    proj_p.add_run(" | ")
    _append_docx_hyperlink(proj_p, "TooLong", "https://example.com/" + ("a" * 310))

    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "CLI Tool"
    table_p = table.cell(0, 1).paragraphs[0]
    table_p.text = "View "
    _append_docx_hyperlink(table_p, "Source", "https://github.com/priya/cli-tool")

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def write_playwright_fixtures(out_dir: Path) -> None:
    """Write the synthetic fixtures needed by frontend Playwright E2E tests."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sample-resume.pdf").write_bytes(build_single_column_pdf())
    (out_dir / "linked-resume.pdf").write_bytes(build_pdf_with_links())
    (out_dir / "sample-resume.docx").write_bytes(build_docx_with_header_and_table())
    (out_dir / "encrypted-resume.pdf").write_bytes(build_encrypted_pdf())
    (out_dir / "scanned-resume.pdf").write_bytes(build_scanned_image_pdf())
    (out_dir / "spoofed-text.pdf").write_bytes(build_fake_pdf_from_text())


def main() -> None:
    """CLI entrypoint for `make fixtures`."""
    parser = argparse.ArgumentParser(description="Generate synthetic M2 resume test fixtures.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("../frontend/tests/.fixtures"),
        help="Destination directory for generated fixture files.",
    )
    args = parser.parse_args()
    write_playwright_fixtures(args.out)


if __name__ == "__main__":
    main()
