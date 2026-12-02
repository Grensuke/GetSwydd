"""Isolated subprocess entrypoint for CPU-bound PDF/DOCX extraction with OS-level timeout."""

import base64
import json
import sys
from typing import Any

from app.resume.extract_text import (
    ResumeExtractionError,
    _extract_docx_sync,
    _extract_pdf_sync,
)


def main() -> None:
    """Read one JSON request on stdin and write plain/decorated text + links as JSON to stdout."""
    raw = sys.stdin.buffer.read()
    payload: dict[str, Any] = json.loads(raw.decode("utf-8"))
    kind = str(payload["kind"])
    file_bytes = base64.b64decode(str(payload["b64"]))
    max_links = int(payload["max_links"])
    max_link_chars = int(payload["max_link_chars"])
    max_pdf_pages = int(payload["max_pdf_pages"])

    try:
        if kind == "pdf":
            plain_text, decorated_text, links = _extract_pdf_sync(
                file_bytes,
                max_pdf_pages=max_pdf_pages,
                max_links=max_links,
                max_link_chars=max_link_chars,
            )
        else:
            plain_text, decorated_text, links = _extract_docx_sync(
                file_bytes,
                max_links=max_links,
                max_link_chars=max_link_chars,
            )
        result = {
            "ok": True,
            "plain_text": plain_text,
            "decorated_text": decorated_text,
            "links": [
                {"url": item.url, "label": item.label, "is_contact": item.is_contact}
                for item in links
            ],
        }
    except ResumeExtractionError as exc:
        result = {"ok": False, "error_code": exc.error_code, "message": exc.message}

    sys.stdout.buffer.write(json.dumps(result).encode("utf-8"))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
