"""HISTORICAL ONE-OFF P2-M0 ARTIFACT — DO NOT RE-RUN.

Automated server-side Unstop fetching and Unstop API probing are permanently disallowed
per ADR-045 (raw HTML pages are JS-only shells and Unstop's data endpoint
/api/v2/public/* falls under Disallow: /api/* in robots.txt). Keep this script only as a
historical P2-M0 spike record; never execute it again or import it from ``app/``.

Original spike constraints preserved for auditability:
- Honest User-Agent read from ``UNSTOP_CONTACT_EMAIL`` (env or ``.env``, never hardcoded)
- Minimum 1.0 second spacing between HTTP requests
- Hard cap of 15 total HTTP requests
- Fail-closed robots.txt check before every URL request
- Immediate abort on any HTTP 403 or 429
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

MAX_REQUESTS = 15
MIN_DELAY_SECONDS = 1.0
REQUEST_TIMEOUT_SECONDS = 15.0
TARGET_PAGE_SAMPLE = 5
MIN_JOBS = 2
MIN_INTERNSHIPS = 2

SITEMAP_INDEX_CANDIDATES = (
    "https://unstop.com/robots.txt",
    "https://unstop.com/sitemap",
    "https://unstop.com/sitemaps/static-sitemap.xml",
)

EMAIL_SCRUB_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _load_contact_email() -> str:
    direct = os.environ.get("UNSTOP_CONTACT_EMAIL", "").strip()
    if direct:
        return direct
    dotenv_path = Path(__file__).resolve().parents[2] / ".env"
    if dotenv_path.is_file():
        for raw_line in dotenv_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            if key.strip() == "UNSTOP_CONTACT_EMAIL":
                cleaned = val.strip().strip('"').strip("'")
                if cleaned:
                    return cleaned
    raise RuntimeError(
        "UNSTOP_CONTACT_EMAIL is missing. Set it in env or .env before running this spike."
    )


class _SimpleRobotsStarRules:
    """Minimal longest-match User-agent: * evaluator for the spike (P2-M2 uses Protego)."""

    def __init__(self, robots_text: str) -> None:
        self.rules: list[tuple[bool, str]] = []
        in_star_group = False
        saw_directive = False
        for raw_line in robots_text.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            field, _, value = line.partition(":")
            fname = field.strip().lower()
            fval = value.strip()
            if fname == "user-agent":
                if saw_directive:
                    in_star_group = False
                    saw_directive = False
                if fval == "*":
                    in_star_group = True
            elif in_star_group and fname in ("allow", "disallow"):
                saw_directive = True
                if fval:
                    self.rules.append((fname == "allow", fval))

    @staticmethod
    def _matches(pattern: str, path_with_query: str) -> bool:
        anchor_end = pattern.endswith("$")
        core = pattern[:-1] if anchor_end else pattern
        regex = "^" + re.escape(core).replace(r"\*", ".*") + ("$" if anchor_end else "")
        return re.match(regex, path_with_query) is not None

    def is_allowed(self, url: str) -> bool:
        parsed = urlparse(url)
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        best_len = -1
        best_allow = True
        for allowed, pattern in self.rules:
            if self._matches(pattern, target):
                plen = len(pattern)
                if plen > best_len or (plen == best_len and allowed and not best_allow):
                    best_len = plen
                    best_allow = allowed
        return best_allow


class _PageInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_title = False
        self._script_kind: str | None = None
        self._buf: list[str] = []
        self.title_parts: list[str] = []
        self.ld_json_blocks: list[str] = []
        self.next_data_raw: str | None = None
        self.has_next_f_flight = False
        self.has_app_root = False
        self.visible_text_len = 0
        self.visible_text_chunks: list[str] = []
        self._skip_text_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        if t == "title":
            self._in_title = True
        elif t == "app-root":
            self.has_app_root = True
        elif t in ("script", "style", "noscript"):
            self._skip_text_depth += 1
        if t == "script":
            stype = attr_map.get("type", "").lower()
            sid = attr_map.get("id", "")
            if "ld+json" in stype:
                self._script_kind = "ld_json"
                self._buf = []
            elif sid == "__NEXT_DATA__":
                self._script_kind = "next_data"
                self._buf = []
            else:
                self._script_kind = "other_script"
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._in_title = False
        elif t in ("script", "style", "noscript") and self._skip_text_depth > 0:
            self._skip_text_depth -= 1
        if t == "script" and self._script_kind is not None:
            payload = "".join(self._buf).strip()
            if self._script_kind == "ld_json" and payload:
                self.ld_json_blocks.append(payload)
            elif self._script_kind == "next_data" and payload:
                self.next_data_raw = payload
            elif self._script_kind == "other_script" and "__next_f" in payload:
                self.has_next_f_flight = True
            self._script_kind = None
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_parts.append(data.strip())
        if self._script_kind is not None:
            self._buf.append(data)
        elif self._skip_text_depth == 0:
            stripped = data.strip()
            if stripped:
                self.visible_text_len += len(stripped)
                if len(self.visible_text_chunks) < 12:
                    self.visible_text_chunks.append(stripped)


class _SpikeClient:
    def __init__(self, user_agent: str, *, max_requests: int = MAX_REQUESTS) -> None:
        self.client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "text/html,application/xml,text/plain"},
            follow_redirects=True,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        self.max_requests = max_requests
        self.request_count = 0
        self._last_request_at = 0.0
        self.robots: _SimpleRobotsStarRules | None = None

    def close(self) -> None:
        self.client.close()

    def get(self, url: str, *, skip_robots_check: bool = False) -> httpx.Response:
        if not skip_robots_check:
            if self.robots is None:
                raise RuntimeError("Refusing request before robots.txt is loaded.")
            if not self.robots.is_allowed(url):
                raise RuntimeError(f"Blocked by robots.txt rule before fetch: {url}")

        if self.request_count >= self.max_requests:
            raise RuntimeError(f"Hard cap of {self.max_requests} HTTP requests reached; stopping.")

        elapsed = time.monotonic() - self._last_request_at
        if self._last_request_at > 0 and elapsed < MIN_DELAY_SECONDS:
            time.sleep(MIN_DELAY_SECONDS - elapsed)

        self.request_count += 1
        self._last_request_at = time.monotonic()
        resp = self.client.get(url)
        if resp.status_code in (403, 429):
            raise RuntimeError(
                f"Upstream returned HTTP {resp.status_code} on {url}; aborting per policy."
            )
        return resp


def _parse_sitemap(xml_text: str) -> tuple[str, list[dict[str, str | None]]]:
    root = ET.fromstring(xml_text)
    tag_name = root.tag.rsplit("}", 1)[-1]
    entries: list[dict[str, str | None]] = []
    for child in root:
        loc_el = next((el for el in child if el.tag.rsplit("}", 1)[-1] == "loc"), None)
        if loc_el is None or not (loc_el.text or "").strip():
            continue
        lastmod_el = next((el for el in child if el.tag.rsplit("}", 1)[-1] == "lastmod"), None)
        entries.append(
            {
                "loc": (loc_el.text or "").strip(),
                "lastmod": (lastmod_el.text or "").strip() if lastmod_el is not None else None,
            }
        )
    return tag_name, entries


def _classify_opportunity_url(url: str) -> str | None:
    path = urlparse(url).path.lower().rstrip("/")
    # Exclude SEO city landing pages like /job/jobs-in-hyderabad or /internship/internship-in-pune
    if "/jobs-in-" in path or "/internship-in-" in path or "/internships-in-" in path:
        return None
    if (path.startswith("/job/") and len(path) > len("/job/")) or (
        path.startswith("/jobs/") and len(path) > len("/jobs/")
    ):
        return "job"
    if (path.startswith("/internship/") and len(path) > len("/internship/")) or (
        path.startswith("/internships/") and len(path) > len("/internships/")
    ):
        return "internship"
    return None


def _scrub_value(val: Any, *, max_str: int = 220) -> Any:
    if isinstance(val, str):
        cleaned = EMAIL_SCRUB_RE.sub("<redacted-email>", val).strip()
        return cleaned[:max_str] + ("..." if len(cleaned) > max_str else "")
    if isinstance(val, list):
        return [_scrub_value(x, max_str=max_str) for x in val[:6]]
    if isinstance(val, dict):
        blocked = {"email", "phone", "mobile", "contact", "created_by", "updated_by", "user"}
        out: dict[str, Any] = {}
        for k, v in list(val.items())[:15]:
            if any(b in str(k).lower() for b in blocked):
                continue
            out[str(k)] = _scrub_value(v, max_str=max_str)
        return out
    return val


def _summarize_ld_json(raw_blocks: list[str]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for raw in raw_blocks:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            summaries.append({"parse_error": True, "preview": _scrub_value(raw, max_str=160)})
            continue
        items = parsed if isinstance(parsed, list) else [parsed]
        for item in items:
            if not isinstance(item, dict):
                continue
            atype = item.get("@type")
            keys = sorted(item.keys())[:30]
            excerpt: dict[str, Any] = {"@type": atype, "keys": keys}
            for k in (
                "title",
                "description",
                "datePosted",
                "validThrough",
                "employmentType",
                "hiringOrganization",
                "jobLocation",
                "jobLocationType",
                "baseSalary",
                "skills",
                "experienceRequirements",
            ):
                if k in item:
                    excerpt[k] = _scrub_value(item[k])
            summaries.append(excerpt)
    return summaries


def _summarize_next_data(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"parse_error": True, "length": len(raw)}
    props = parsed.get("props", {}) if isinstance(parsed, dict) else {}
    page_props = props.get("pageProps", {}) if isinstance(props, dict) else {}
    page_keys = sorted(page_props.keys())[:30] if isinstance(page_props, dict) else []
    data_obj = None
    if isinstance(page_props, dict):
        for candidate in ("data", "competition", "job", "details", "opportunity", "post"):
            if isinstance(page_props.get(candidate), dict):
                sub = page_props[candidate]
                sample_fields = {
                    k: _scrub_value(sub[k])
                    for k in (
                        "id",
                        "title",
                        "type",
                        "sub_type",
                        "organisation",
                        "company_name",
                        "jobDetail",
                        "locations",
                        "start_date",
                        "end_date",
                        "regnRequirements",
                        "filters",
                        "required_skills",
                        "details",
                    )
                    if k in sub
                }
                data_obj = {
                    "key": candidate,
                    "subkeys": sorted(sub.keys())[:35],
                    "sample_fields": sample_fields,
                }
                break
    return {
        "length": len(raw),
        "top_keys": sorted(parsed.keys())[:15] if isinstance(parsed, dict) else [],
        "pageProps_keys": page_keys,
        "primary_data_object": data_obj,
    }


def _diff_live_robots_vs_fixture(live_text: str) -> dict[str, Any]:
    fixture_path = (
        Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "unstop" / "robots.txt"
    )
    if not fixture_path.is_file():
        return {"fixture_found": False}
    fixture_lines = fixture_path.read_text(encoding="utf-8").splitlines()
    live_lines = live_text.splitlines()
    diff = list(
        difflib.unified_diff(
            fixture_lines,
            live_lines,
            fromfile="fixture/robots.txt (Appendix A)",
            tofile="live/robots.txt",
            lineterm="",
        )
    )
    return {
        "fixture_found": True,
        "exact_match": len(diff) == 0,
        "fixture_lines": len(fixture_lines),
        "live_lines": len(live_lines),
        "diff_preview": diff[:60],
    }


def run_spike(
    *,
    max_requests: int = MAX_REQUESTS,
    sitemap_urls: tuple[str, ...] = SITEMAP_INDEX_CANDIDATES[1:],
    page_sample_limit: int = TARGET_PAGE_SAMPLE,
    explicit_page_urls: tuple[str, ...] = (),
    use_cached_robots_fixture: bool = False,
) -> int:
    email = _load_contact_email()
    ua = f"GetSwyddBot/0.1-spike (+https://github.com/Grensuke/GetSwydd; contact: {email})"
    client = _SpikeClient(ua, max_requests=max_requests)
    report: dict[str, Any] = {
        "user_agent_logged": (
            "GetSwyddBot/0.1-spike (+https://github.com/Grensuke/GetSwydd; contact: <redacted>)"
        ),
        "max_requests": max_requests,
        "requests_used": 0,
        "robots_diff": None,
        "sitemaps": [],
        "candidate_counts": {"job": 0, "internship": 0},
        "pages": [],
        "go_no_go": "UNKNOWN",
    }

    job_urls: list[str] = []
    internship_urls: list[str] = []
    job_sitemaps: list[str] = []
    internship_sitemaps: list[str] = []
    other_sitemaps: list[str] = []
    seen_sitemaps: set[str] = set()

    def _enqueue_sitemap(loc: str) -> None:
        if not loc or loc in seen_sitemaps:
            return
        seen_sitemaps.add(loc)
        low = loc.lower()
        if "intern" in low:
            internship_sitemaps.append(loc)
        elif "job" in low:
            job_sitemaps.append(loc)
        elif any(tok in low for tok in ("opp", "hiring", "sitemap")):
            other_sitemaps.append(loc)

    def _next_child_sitemap() -> str | None:
        if len(job_urls) < MIN_JOBS and job_sitemaps:
            return job_sitemaps.pop(0)
        if len(internship_urls) < MIN_INTERNSHIPS and internship_sitemaps:
            return internship_sitemaps.pop(0)
        if job_sitemaps:
            return job_sitemaps.pop(0)
        if internship_sitemaps:
            return internship_sitemaps.pop(0)
        if other_sitemaps:
            return other_sitemaps.pop(0)
        return None

    try:
        fixture_path = (
            Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "unstop" / "robots.txt"
        )
        if use_cached_robots_fixture and fixture_path.is_file():
            client.robots = _SimpleRobotsStarRules(fixture_path.read_text(encoding="utf-8"))
            report["robots_diff"] = {"used_verified_fixture": True}
        else:
            # Request 1: robots.txt (fail closed)
            robots_resp = client.get("https://unstop.com/robots.txt", skip_robots_check=True)
            if robots_resp.status_code != 200:
                raise RuntimeError(f"robots.txt returned HTTP {robots_resp.status_code}; aborting.")
            client.robots = _SimpleRobotsStarRules(robots_resp.text)
            report["robots_diff"] = _diff_live_robots_vs_fixture(robots_resp.text)

        if explicit_page_urls:
            selected = list(explicit_page_urls)
        else:
            selected = []
            # Primary or caller-specified sitemaps
            for sm_url in sitemap_urls:
                seen_sitemaps.add(sm_url)
                resp = client.get(sm_url)
                sm_info: dict[str, Any] = {
                    "url": sm_url,
                    "status": resp.status_code,
                    "content_type": resp.headers.get("content-type"),
                }
                if resp.status_code == 200:
                    try:
                        kind, entries = _parse_sitemap(resp.text)
                        sm_info["root_tag"] = kind
                        sm_info["entry_count"] = len(entries)
                        sm_info["has_lastmod"] = any(bool(e["lastmod"]) for e in entries)
                        sm_info["sample_locs"] = [e["loc"] for e in entries[:12]]
                        sm_info["job_urls_in_this_sitemap"] = sum(
                            1 for e in entries if _classify_opportunity_url(e["loc"] or "") == "job"
                        )
                        sm_info["internship_urls_in_this_sitemap"] = sum(
                            1
                            for e in entries
                            if _classify_opportunity_url(e["loc"] or "") == "internship"
                        )
                        if kind == "sitemapindex":
                            for e in entries:
                                _enqueue_sitemap(e["loc"] or "")
                        else:
                            for e in entries:
                                loc = e["loc"] or ""
                                cls = _classify_opportunity_url(loc)
                                if cls == "job" and loc not in job_urls:
                                    job_urls.append(loc)
                                elif cls == "internship" and loc not in internship_urls:
                                    internship_urls.append(loc)
                    except ET.ParseError as exc:
                        sm_info["xml_parse_error"] = str(exc)
                        sm_info["preview"] = _scrub_value(resp.text, max_str=250)
                report["sitemaps"].append(sm_info)

            # Inspect child sitemaps if needed while reserving budget for listing fetches
            while client.request_count < max_requests - page_sample_limit:
                if len(job_urls) >= MIN_JOBS + 1 and len(internship_urls) >= MIN_INTERNSHIPS:
                    break
                child_url = _next_child_sitemap()
                if child_url is None:
                    break
                if not client.robots.is_allowed(child_url):
                    continue
                resp = client.get(child_url)
                c_info: dict[str, Any] = {"url": child_url, "status": resp.status_code}
                if resp.status_code == 200:
                    try:
                        kind, entries = _parse_sitemap(resp.text)
                        c_info["root_tag"] = kind
                        c_info["entry_count"] = len(entries)
                        c_info["has_lastmod"] = any(bool(e["lastmod"]) for e in entries)
                        c_info["sample_locs"] = [e["loc"] for e in entries[:6]]
                        c_info["job_urls_in_this_sitemap"] = sum(
                            1 for e in entries if _classify_opportunity_url(e["loc"] or "") == "job"
                        )
                        c_info["internship_urls_in_this_sitemap"] = sum(
                            1
                            for e in entries
                            if _classify_opportunity_url(e["loc"] or "") == "internship"
                        )
                        if kind == "sitemapindex":
                            for e in entries:
                                _enqueue_sitemap(e["loc"] or "")
                        else:
                            for e in entries:
                                loc = e["loc"] or ""
                                cls = _classify_opportunity_url(loc)
                                if cls == "job" and loc not in job_urls:
                                    job_urls.append(loc)
                                elif cls == "internship" and loc not in internship_urls:
                                    internship_urls.append(loc)
                    except ET.ParseError as exc:
                        c_info["xml_parse_error"] = str(exc)
                report["sitemaps"].append(c_info)

            report["candidate_counts"] = {
                "job": len(job_urls),
                "internship": len(internship_urls),
            }

            selected.extend(job_urls[:3])
            selected.extend(internship_urls[:2])
            if len(selected) < page_sample_limit:
                remaining = [u for u in (*job_urls, *internship_urls) if u not in selected]
                selected.extend(remaining[: page_sample_limit - len(selected)])

        for page_url in selected[:page_sample_limit]:
            if client.request_count >= max_requests:
                break
            resp = client.get(page_url)
            inspector = _PageInspector()
            inspector.feed(resp.text)
            ld_summary = _summarize_ld_json(inspector.ld_json_blocks)
            next_summary = _summarize_next_data(inspector.next_data_raw)
            has_job_posting = any(
                str(b.get("@type", "")).lower() == "jobposting" for b in ld_summary
            )
            has_next_job_data = bool(
                next_summary and next_summary.get("primary_data_object") is not None
            )
            report["pages"].append(
                {
                    "url": page_url,
                    "kind": _classify_opportunity_url(page_url),
                    "status": resp.status_code,
                    "html_bytes": len(resp.text),
                    "visible_text_chars": inspector.visible_text_len,
                    "visible_text_preview": _scrub_value(
                        " | ".join(inspector.visible_text_chunks), max_str=220
                    ),
                    "title": _scrub_value(" ".join(inspector.title_parts), max_str=140),
                    "has_job_posting_ld_json": has_job_posting,
                    "ld_json_blocks": ld_summary,
                    "has_next_data": next_summary is not None,
                    "has_next_job_data": has_next_job_data,
                    "has_next_f_flight": inspector.has_next_f_flight,
                    "has_app_root": inspector.has_app_root,
                    "next_data_summary": next_summary,
                }
            )

        structured_hits = sum(
            1
            for p in report["pages"]
            if p["status"] == 200 and (p["has_job_posting_ld_json"] or p["has_next_job_data"])
        )
        if len(report["pages"]) == 0:
            report["go_no_go"] = "NO_CANDIDATE_URLS_IN_SITEMAPS"
        elif structured_hits > 0:
            report["go_no_go"] = "GO_P2_M2_STRUCTURED_HTML"
        else:
            report["go_no_go"] = "NO_GO_JS_ONLY_REORDER_RECOMMENDED"
    finally:
        report["requests_used"] = client.request_count
        client.close()

    output = json.dumps(report, indent=2)
    output = output.replace(email, "<redacted>")
    print(output)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Unstop P2-M0 bounded feasibility spike")
    parser.add_argument("--max-requests", type=int, default=MAX_REQUESTS)
    parser.add_argument("--pages", type=int, default=TARGET_PAGE_SAMPLE)
    parser.add_argument("--sitemap", action="append", default=[])
    parser.add_argument("--page-url", action="append", default=[])
    parser.add_argument("--use-cached-robots-fixture", action="store_true")
    args = parser.parse_args()
    sitemaps = tuple(args.sitemap) if args.sitemap else SITEMAP_INDEX_CANDIDATES[1:]
    return run_spike(
        max_requests=args.max_requests,
        sitemap_urls=sitemaps,
        page_sample_limit=args.pages,
        explicit_page_urls=tuple(args.page_url),
        use_cached_robots_fixture=args.use_cached_robots_fixture,
    )


if __name__ == "__main__":
    sys.exit(main())
