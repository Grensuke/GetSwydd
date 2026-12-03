"""Dependency-free HTML-to-plain-text cleaner for untrusted job descriptions."""

import html
import re
from html.parser import HTMLParser

_IGNORED_TAGS = frozenset({"script", "style", "noscript", "iframe", "svg", "head"})
_BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "header",
        "footer",
        "aside",
        "blockquote",
        "pre",
        "ul",
        "ol",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "br",
        "hr",
    }
)


class _TextExtractorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._ignore_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        lower = tag.lower()
        if lower in _IGNORED_TAGS:
            self._ignore_depth += 1
            return
        if self._ignore_depth > 0:
            return
        if lower in _BLOCK_TAGS:
            self._chunks.append("\n")
            if lower == "li":
                self._chunks.append("- ")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _IGNORED_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
            return
        if self._ignore_depth > 0:
            return
        if lower in _BLOCK_TAGS and lower != "br":
            self._chunks.append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if self._ignore_depth == 0 and tag.lower() in {"br", "hr"}:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignore_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        raw = "".join(self._chunks)
        lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in raw.splitlines()]
        collapsed = "\n".join(lines)
        return re.sub(r"\n{3,}", "\n\n", collapsed).strip()


def strip_html_to_text(raw_content: str) -> str:
    """Safely convert raw or entity-escaped HTML job descriptions into clean plain text."""
    if not raw_content:
        return ""
    # Greenhouse escapes HTML inside JSON (`&lt;p&gt;...`); unescape twice max for safe parsing
    decoded = html.unescape(raw_content)
    if "&lt;" in decoded and "<" not in decoded:
        decoded = html.unescape(decoded)

    if "<" not in decoded and ">" not in decoded:
        lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in decoded.splitlines()]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()

    parser = _TextExtractorParser()
    parser.feed(decoded)
    parser.close()
    return parser.get_text()
