"""Deterministic Indian national ID & document-number masking for extracted resume text."""

import re

_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)

_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

_VERHOEFF_INV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)

# Canonical 12-digit Aadhaar and 16-digit Aadhaar VID formats, avoiding '+' prefix
_AADHAAR_RE = re.compile(r"(?<![\d+])(?:[2-9]\d{11}|[2-9]\d{3}(?:[ -]\d{4}){2})(?!\d)")
_VID_RE = re.compile(r"(?<![\d+])(?:\d{16}|\d{4}(?:[ -]\d{4}){3})(?!\d)")
_PAN_KW_RE = re.compile(
    r"(?i)\b(pan(?:\s+(?:no\.?|number|card|id|#))?\s*[:#-]?\s*)([a-z]{5}\d{4}[a-z])\b"
)
_PAN_RE = re.compile(r"(?<![A-Za-z0-9/._-])([A-Za-z]{5}\d{4}[A-Za-z])(?![A-Za-z0-9/._-])")
_PASSPORT_KW_RE = re.compile(
    r"(?i)\b(passport(?:\s+(?:no\.?|number|num|id|#))?\s*[:#-]?\s*)([A-Z]\d{7})\b"
)


def compute_verhoeff_check_digit(payload: str) -> str:
    """Compute the trailing Verhoeff check digit for a numeric string."""
    c = 0
    for idx, ch in enumerate(reversed(payload), start=1):
        c = _VERHOEFF_D[c][_VERHOEFF_P[idx % 8][int(ch)]]
    return str(_VERHOEFF_INV[c])


def is_valid_verhoeff(digits: str) -> bool:
    """Return True when the digit string passes Verhoeff checksum validation."""
    if not digits or not digits.isdigit():
        return False
    c = 0
    for idx, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[idx % 8][int(ch)]]
    return c == 0


def _looks_like_indian_mobile(digits: str, full_text: str, start: int) -> bool:
    """Return True if a candidate resembles a +91/91-prefixed 10-digit Indian mobile number."""
    if start > 0 and full_text[start - 1] == "+":
        return True
    return len(digits) == 12 and digits.startswith("91") and digits[2] in "6789"


def mask_sensitive_ids(text: str) -> str:
    """Mask Aadhaar (12-digit), Aadhaar VID (16-digit), PAN, and keyword-anchored Passport IDs.

    Preserves phone numbers (e.g., '+919876543210', '9876543210 8765432109'),
    Verhoeff-invalid numbers, and standalone alphanumeric roll/ID codes.
    """

    def _replace_vid(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"[ -]", "", raw)
        if is_valid_verhoeff(digits):
            return "[REDACTED_AADHAAR_VID]"
        return raw

    def _replace_aadhaar(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"[ -]", "", raw)
        if _looks_like_indian_mobile(digits, text, match.start()):
            return raw
        if is_valid_verhoeff(digits):
            return "[REDACTED_AADHAAR]"
        return raw

    masked = _VID_RE.sub(_replace_vid, text)
    masked = _AADHAAR_RE.sub(_replace_aadhaar, masked)
    masked = _PAN_KW_RE.sub(r"\1[REDACTED_PAN]", masked)
    masked = _PAN_RE.sub("[REDACTED_PAN]", masked)
    masked = _PASSPORT_KW_RE.sub(r"\1[REDACTED_PASSPORT]", masked)
    return masked
