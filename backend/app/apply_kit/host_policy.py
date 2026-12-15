"""Strict site allowlist and SSRF validation for P2-M5 extension autofill targets."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.core.errors import PolicyViolationError, ValidationDomainError
from app.schemas.apply_kit_extension import SupportedSiteFamily

_REFUSED_HOST_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("internshala.com", "Internshala"),
    ("naukri.com", "Naukri"),
    ("linkedin.com", "LinkedIn"),
    ("lnkd.in", "LinkedIn"),
)

_GREENHOUSE_HOSTS: frozenset[str] = frozenset(
    {
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
        "job-boards.eu.greenhouse.io",
        "boards.eu.greenhouse.io",
    }
)
_LEVER_HOSTS: frozenset[str] = frozenset({"jobs.lever.co", "jobs.eu.lever.co"})
_UNSTOP_HOSTS: frozenset[str] = frozenset({"unstop.com", "www.unstop.com"})
_UNSTOP_JOB_PATH_RE = re.compile(r"^/(?:jobs|internships|competitions)(?:/|$)", re.IGNORECASE)
_LOCALHOST_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost"})


@dataclass(frozen=True, slots=True)
class SupportedAutofillTarget:
    """Validated autofill site classification derived purely from URL/frame origins."""

    site_family: SupportedSiteFamily
    normalized_url: str
    normalized_host: str
    canonical_match_url: str
    is_embedded_greenhouse: bool = False


def _is_private_or_reserved_host(host: str) -> bool:
    lowered = host.lower().strip(".")
    if not lowered or lowered in _LOCALHOST_HOSTS or lowered.endswith((".local", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(lowered)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        return "." not in lowered


def _canonical_match_url(url_str: str) -> str:
    parsed = urlsplit(url_str)
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme.lower()}://{(parsed.hostname or '').lower()}{path}"


def validate_supported_autofill_target(
    raw_url: str,
    *,
    frame_origins: Sequence[str] = (),
    allow_localhost: bool = False,
) -> SupportedAutofillTarget:
    """Enforce Greenhouse, Lever, and Unstop (+ dev localhost fixtures) autofill allowlist."""
    cleaned = (raw_url or "").strip()
    if not cleaned or len(cleaned) > 1000 or any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValidationDomainError("Invalid target page URL.", code="INVALID_TARGET_URL")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower().strip(".")
    if scheme not in {"http", "https"} or not parsed.netloc or not host:
        raise ValidationDomainError(
            "Target page must use a valid http:// or https:// URL.",
            code="INVALID_TARGET_URL",
        )
    if parsed.username is not None or parsed.password is not None:
        raise ValidationDomainError(
            "Target URL must not contain embedded credentials.",
            code="INVALID_TARGET_URL",
        )

    is_local = host in _LOCALHOST_HOSTS
    if is_local:
        if not allow_localhost:
            raise PolicyViolationError(
                "Localhost form targets are blocked in production.",
                code="AUTOFILL_HOST_NOT_SUPPORTED",
            )
        return SupportedAutofillTarget(
            site_family="local_fixture",
            normalized_url=cleaned,
            normalized_host=host,
            canonical_match_url=_canonical_match_url(cleaned),
        )

    if scheme != "https" or _is_private_or_reserved_host(host):
        raise PolicyViolationError(
            "Autofill is allowed only on supported public HTTPS application pages.",
            code="AUTOFILL_HOST_NOT_SUPPORTED",
        )

    # Enforce refused-platform policy (LinkedIn, Naukri, Internshala never allowed).
    for suffix, display in _REFUSED_HOST_SUFFIXES:
        if host == suffix or host.endswith(f".{suffix}"):
            raise PolicyViolationError(
                f"Direct autofill or capture from {display} ({host}) is not allowed.",
                code="PLATFORM_EXCLUDED_BY_POLICY",
            )

    if host in _GREENHOUSE_HOSTS:
        return SupportedAutofillTarget(
            site_family="greenhouse",
            normalized_url=cleaned,
            normalized_host=host,
            canonical_match_url=_canonical_match_url(cleaned),
        )

    if host in _LEVER_HOSTS:
        return SupportedAutofillTarget(
            site_family="lever",
            normalized_url=cleaned,
            normalized_host=host,
            canonical_match_url=_canonical_match_url(cleaned),
        )

    if host in _UNSTOP_HOSTS and _UNSTOP_JOB_PATH_RE.match(parsed.path or "/"):
        return SupportedAutofillTarget(
            site_family="unstop",
            normalized_url=cleaned,
            normalized_host=host,
            canonical_match_url=_canonical_match_url(cleaned),
        )

    # Embedded Greenhouse form iframe (#grnhse_iframe) inside an employer's career page
    for origin in frame_origins:
        origin_parsed = urlsplit((origin or "").strip())
        frame_host = (origin_parsed.hostname or "").lower().strip(".")
        if origin_parsed.scheme.lower() == "https" and frame_host in _GREENHOUSE_HOSTS:
            return SupportedAutofillTarget(
                site_family="greenhouse",
                normalized_url=cleaned,
                normalized_host=host,
                canonical_match_url=_canonical_match_url(cleaned),
                is_embedded_greenhouse=True,
            )

    raise PolicyViolationError(
        "Autofill in P2-M5 supports Greenhouse, Lever, and Unstop application pages only. "
        "Open your Apply Kit checklist in GetSwydd to copy fields manually on this site.",
        code="AUTOFILL_HOST_NOT_SUPPORTED",
    )
