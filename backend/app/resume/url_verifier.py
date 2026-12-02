"""Deterministic symmetric verification of contact vs project URLs against M2 links & text."""

import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from app.resume.extract_text import _CONTACT_HOSTS, is_contact_link, normalize_http_url
from app.schemas.profile import ResumeProfile

_VISIBLE_URL_RE = re.compile(r"https?://[^\s<>\"'\])}]+", re.IGNORECASE)


def _canonical_key(url: str) -> str:
    return url.strip().rstrip("/").lower()


def _is_https_url(url: str) -> bool:
    return urlsplit(url).scheme.lower() == "https"


def _is_social_contact_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    return host in _CONTACT_HOSTS or host.endswith(".linkedin.com")


def verify_profile_urls_detailed(
    profile: ResumeProfile,
    *,
    extracted_links: Sequence[dict[str, Any]] | None,
    extracted_text: str,
    max_link_chars: int = 300,
    allow_manual_https: bool = False,
) -> tuple[ResumeProfile, int, list[str]]:
    """Verify URLs strictly against resume links or (if manual edit) valid https URLs."""
    allowed_by_key: dict[str, str] = {}
    contact_flags: dict[str, bool] = {}

    for item in extracted_links or []:
        norm = normalize_http_url(str(item.get("url", "")), max_chars=max_link_chars)
        if norm is None:
            continue
        key = _canonical_key(norm)
        if key not in allowed_by_key:
            allowed_by_key[key] = norm
            contact_flags[key] = bool(item.get("is_contact", False))

    # Evidence fallback strictly preserves inferred classification for resume-text-only URLs.
    for raw_match in _VISIBLE_URL_RE.findall(extracted_text):
        norm = normalize_http_url(raw_match.rstrip(".,;:"), max_chars=max_link_chars)
        if norm is None:
            continue
        key = _canonical_key(norm)
        if key not in allowed_by_key:
            allowed_by_key[key] = norm
            contact_flags[key] = is_contact_link(norm)

    dropped_count = 0
    warnings: list[str] = []

    verified_contact_links: dict[str, str] = {}
    seen_contact_keys: set[str] = set()
    for label, raw_url in profile.contact.links.items():
        clean_label = label.strip() or "website"
        norm = normalize_http_url(raw_url, max_chars=max_link_chars)
        if norm is None:
            dropped_count += 1
            warnings.append(f"Removed invalid or unsafe link '{clean_label}' from Contact links.")
            continue
        key = _canonical_key(norm)
        if key in allowed_by_key:
            if not contact_flags.get(key, False):
                dropped_count += 1
                warnings.append(
                    f"Removed project URL '{clean_label}' from Contact links; "
                    "add it under a project instead."
                )
                continue
            final_url = allowed_by_key[key]
        elif allow_manual_https and _is_https_url(norm):
            final_url = norm
        else:
            dropped_count += 1
            warnings.append(
                f"Removed unverified or non-HTTPS link '{clean_label}' from Contact links."
            )
            continue

        if key in seen_contact_keys:
            dropped_count += 1
            warnings.append(f"Removed duplicate link '{clean_label}' from Contact links.")
            continue
        seen_contact_keys.add(key)
        verified_contact_links[clean_label] = final_url

    verified_projects = []
    for proj in profile.projects:
        kept_urls: list[str] = []
        seen_proj_keys: set[str] = set()
        proj_label = proj.name.strip() or "Untitled project"
        for raw_url in proj.links:
            norm = normalize_http_url(raw_url, max_chars=max_link_chars)
            if norm is None:
                dropped_count += 1
                warnings.append(f"Removed invalid or unsafe URL from project '{proj_label}'.")
                continue
            key = _canonical_key(norm)
            if key in allowed_by_key:
                if contact_flags.get(key, False):
                    dropped_count += 1
                    warnings.append(
                        f"Removed personal/contact URL from project '{proj_label}'; "
                        "keep contact links in Contact details."
                    )
                    continue
                final_url = allowed_by_key[key]
            elif allow_manual_https and _is_https_url(norm):
                if _is_social_contact_host(norm):
                    dropped_count += 1
                    warnings.append(
                        f"Removed personal/contact URL from project '{proj_label}'; "
                        "keep contact links in Contact details."
                    )
                    continue
                final_url = norm
            else:
                dropped_count += 1
                warnings.append(f"Removed unverified or non-HTTPS URL from project '{proj_label}'.")
                continue

            if key in seen_proj_keys:
                dropped_count += 1
                continue
            seen_proj_keys.add(key)
            kept_urls.append(final_url)
        verified_projects.append(proj.model_copy(update={"links": kept_urls}))

    updated_contact = profile.contact.model_copy(update={"links": verified_contact_links})
    return (
        profile.model_copy(update={"contact": updated_contact, "projects": verified_projects}),
        dropped_count,
        warnings,
    )


def verify_profile_urls(
    profile: ResumeProfile,
    *,
    extracted_links: Sequence[dict[str, Any]] | None,
    extracted_text: str,
    max_link_chars: int = 300,
    allow_manual_https: bool = False,
) -> tuple[ResumeProfile, int]:
    """Allow only verified http/https URLs strictly within their contact vs project category."""
    updated, dropped_count, _warnings = verify_profile_urls_detailed(
        profile,
        extracted_links=extracted_links,
        extracted_text=extracted_text,
        max_link_chars=max_link_chars,
        allow_manual_https=allow_manual_https,
    )
    return updated, dropped_count
