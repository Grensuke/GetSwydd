"""Test-time synthetic PDF/DOCX fixture generators (no committed binaries)."""

import argparse
import io
import zipfile
from pathlib import Path

import docx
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


def write_playwright_fixtures(out_dir: Path) -> None:
    """Write the synthetic fixtures needed by frontend Playwright E2E tests."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "sample-resume.pdf").write_bytes(build_single_column_pdf())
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
