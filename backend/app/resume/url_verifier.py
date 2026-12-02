"""Deterministic verification of extracted URLs against M2 extracted_links and resume text."""

import re
from collections.abc import Sequence
from typing import Any

from app.resume.extract_text import is_contact_link, normalize_http_url
from app.schemas.profile import ResumeProfile

_VISIBLE_URL_RE = re.compile(r"https?://[^\s<>\"'\])}]+", re.IGNORECASE)


def _canonical_key(url: str) -> str:
    return url.strip().rstrip("/").lower()


def verify_profile_urls(
    profile: ResumeProfile,
    *,
    extracted_links: Sequence[dict[str, Any]] | None,
    extracted_text: str,
    max_link_chars: int = 300,
) -> tuple[ResumeProfile, int]:
    """Allow only http/https URLs verified against extracted_links or original resume text."""
    allowed_by_key: dict[str, str] = {}
    contact_flags: dict[str, bool] = {}

    for item in extracted_links or []:
        norm = normalize_http_url(str(item.get("url", "")), max_chars=max_link_chars)
        if norm is None:
            continue
        key = _canonical_key(norm)
        allowed_by_key.setdefault(key, norm)
        contact_flags[key] = bool(item.get("is_contact", False))

    for raw_match in _VISIBLE_URL_RE.findall(extracted_text):
        norm = normalize_http_url(raw_match.rstrip(".,;:"), max_chars=max_link_chars)
        if norm is None:
            continue
        key = _canonical_key(norm)
        allowed_by_key.setdefault(key, norm)
        contact_flags.setdefault(key, is_contact_link(norm))

    dropped_count = 0

    verified_contact_links: dict[str, str] = {}
    for label, raw_url in profile.contact.links.items():
        norm = normalize_http_url(raw_url, max_chars=max_link_chars)
        if norm is None:
            dropped_count += 1
            continue
        key = _canonical_key(norm)
        if key not in allowed_by_key:
            dropped_count += 1
            continue
        verified_contact_links[label] = allowed_by_key[key]

    verified_projects = []
    for proj in profile.projects:
        kept_urls: list[str] = []
        seen_proj_keys: set[str] = set()
        for raw_url in proj.links:
            norm = normalize_http_url(raw_url, max_chars=max_link_chars)
            if norm is None:
                dropped_count += 1
                continue
            key = _canonical_key(norm)
            if key not in allowed_by_key:
                dropped_count += 1
                continue
            if contact_flags.get(key, False):
                # Keep contact-only URLs out of project.links cleanly.
                dropped_count += 1
                continue
            if key not in seen_proj_keys:
                seen_proj_keys.add(key)
                kept_urls.append(allowed_by_key[key])
        verified_projects.append(proj.model_copy(update={"links": kept_urls}))

    updated_contact = profile.contact.model_copy(update={"links": verified_contact_links})
    return (
        profile.model_copy(update={"contact": updated_contact, "projects": verified_projects}),
        dropped_count,
    )
