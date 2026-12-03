"""Unit tests for M5 job location parser, URL/HTML hygiene, redaction, and source adapters."""

import json
from datetime import UTC, date, datetime

import httpx
import pytest
import respx
from app.core.locations import normalize_city_name, parse_job_location
from app.jobs.dedupe import dedupe_raw_jobs_by_external_id
from app.jobs.html_clean import strip_html_to_text
from app.jobs.http import (
    CircuitBreakerOpenError,
    JobSourceFetchError,
    SourceCircuitBreaker,
    fetch_json_with_resilience,
    redact_sensitive_text,
)
from app.jobs.models import RawJob
from app.jobs.normalize import (
    compute_canonical_key,
    normalize_raw_job,
    sanitize_raw_payload,
    should_drop_by_seniority,
    validate_apply_url,
)
from app.jobs.sources import AdzunaSource, GreenhouseSource, LeverSource, ManualCsvSource


def test_parse_job_location_realistic_ats_strings_and_remote_gate() -> None:
    """Verify multi-part ATS location resolution, remote flags, and India/APAC gate."""
    with pytest.raises(ValueError, match="remote_ok"):
        normalize_city_name("remote")

    bengaluru = parse_job_location("Bengaluru, Karnataka, India")
    assert bengaluru.city == "Bengaluru"
    assert bengaluru.country == "India"
    assert bengaluru.is_remote is False
    assert bengaluru.india_eligible is True
    assert bengaluru.location_raw == "Bengaluru, Karnataka, India"

    whitefield = parse_job_location("Whitefield, Bangalore")
    assert whitefield.city == "Bengaluru"
    assert whitefield.country == "India"
    assert whitefield.india_eligible is True

    groww_loc = parse_job_location("Bengaluru-VTP, India")
    assert groww_loc.city == "Bengaluru"
    assert groww_loc.country == "India"
    assert groww_loc.india_eligible is True

    hyderabad_remote = parse_job_location("Hyderabad / Remote")
    assert hyderabad_remote.city == "Hyderabad"
    assert hyderabad_remote.country == "India"
    assert hyderabad_remote.is_remote is True
    assert hyderabad_remote.india_eligible is True

    india_remote = parse_job_location("Remote, India")
    assert india_remote.city is None
    assert india_remote.country == "India"
    assert india_remote.is_remote is True
    assert india_remote.india_eligible is True

    apac_remote = parse_job_location("Remote - APAC")
    assert apac_remote.is_remote is True
    assert apac_remote.india_eligible is True

    plain_remote = parse_job_location("Remote")
    assert plain_remote.is_remote is True
    assert plain_remote.india_eligible is False

    us_remote = parse_job_location("Remote - US", workplace_type="remote")
    assert us_remote.country == "United States"
    assert us_remote.is_remote is True
    assert us_remote.india_eligible is False

    sf = parse_job_location("San Francisco, CA (Hybrid)")
    assert sf.country == "United States"
    assert sf.india_eligible is False

    indiana = parse_job_location("Indianapolis, IN")
    assert indiana.country == "United States"
    assert indiana.india_eligible is False


def test_seniority_prefilter_and_apply_url_validation() -> None:
    """Senior titles are filtered cleanly while internships survive; unsafe URLs fail."""
    assert should_drop_by_seniority("Staff Software Engineer") is True
    assert should_drop_by_seniority("Senior Backend Developer") is True
    assert should_drop_by_seniority("Principal Architect") is True
    assert should_drop_by_seniority("Tech Lead - Platform") is True
    assert should_drop_by_seniority("Director of Engineering") is True

    assert should_drop_by_seniority("Software Engineering Intern") is False
    assert should_drop_by_seniority("Software Engineer - New Grad") is False
    assert should_drop_by_seniority("Senior Research Intern") is False
    assert should_drop_by_seniority("Backend Developer (SDE-1)") is False
    assert should_drop_by_seniority("Staff Software Engineer", enabled=False) is False

    assert validate_apply_url("https://boards.greenhouse.io/acme/jobs/123")
    with pytest.raises(ValueError, match="http or https"):
        validate_apply_url("javascript:alert(1)")
    with pytest.raises(ValueError, match="http or https"):
        validate_apply_url("data:text/html,<script>")
    with pytest.raises(ValueError, match="http or https"):
        validate_apply_url("/jobs/relative")


def test_html_cleaner_raw_json_bounds_and_secret_redaction() -> None:
    """Verify entity-encoded HTML cleanup, 16KB raw_json cap, and query secret redaction."""
    raw_html = (
        "&lt;p&gt;Build scalable APIs.&lt;/p&gt;"
        "&lt;script&gt;alert('xss')&lt;/script&gt;"
        "&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;li&gt;PostgreSQL&lt;/li&gt;&lt;/ul&gt;"
    )
    cleaned = strip_html_to_text(raw_html)
    assert "Build scalable APIs." in cleaned
    assert "- Python" in cleaned
    assert "- PostgreSQL" in cleaned
    assert "alert" not in cleaned
    assert "<p>" not in cleaned

    secrets = ("my_secret_app_key_987", "my_app_id_123")
    redacted_msg = redact_sensitive_text(
        "Failed GET https://api.adzuna.com/v1/api/jobs/in/search/1?"
        "app_id=my_app_id_123&app_key=my_secret_app_key_987",
        secrets,
    )
    assert "my_secret_app_key_987" not in redacted_msg
    assert "my_app_id_123" not in redacted_msg
    assert "app_key=[REDACTED]" in redacted_msg

    huge_raw = {
        "id": "job-1",
        "content": "<p>" + ("Huge HTML " * 5000) + "</p>",
        "metadata": [{"note": "x" * 20_000}],
        "callback_url": "https://example.com?app_key=my_secret_app_key_987",
    }
    compact = sanitize_raw_payload(huge_raw, extra_secrets=secrets, max_bytes=16_384)
    assert "content" not in compact
    assert len(json.dumps(compact).encode("utf-8")) <= 16_384
    assert "my_secret_app_key_987" not in json.dumps(compact)


def test_content_hash_stable_across_timestamps_and_invalidated_on_changes() -> None:
    """Volatile timestamps must not perturb content_hash; meaningful field edits must."""
    base = RawJob(
        external_id="101",
        title="Backend Intern",
        company="Acme Technologies Pvt. Ltd.",
        location_raw="Bengaluru, Karnataka, India",
        description_html_or_text="<p>Python and FastAPI.</p>",
        apply_url="https://acme.example/jobs/101",
        raw_payload={"id": "101"},
        posted_at_raw="2026-12-01T08:00:00Z",
        deadline_raw="2026-12-20",
        deadline_source="source_field",
        salary_min=30000,
        salary_max=40000,
        currency="INR",
        compensation_period="monthly",
    )
    ts_changed = RawJob(
        external_id=base.external_id,
        title=base.title,
        company=base.company,
        location_raw=base.location_raw,
        description_html_or_text=base.description_html_or_text,
        apply_url=base.apply_url,
        raw_payload={"id": "101", "updated_at": "2026-12-03T12:00:00Z"},
        posted_at_raw="2026-12-03T12:00:00Z",
        deadline_raw=base.deadline_raw,
        deadline_source=base.deadline_source,
        salary_min=base.salary_min,
        salary_max=base.salary_max,
        currency=base.currency,
        compensation_period=base.compensation_period,
    )
    n1 = normalize_raw_job(base)
    n2 = normalize_raw_job(ts_changed)
    assert n1.content_hash == n2.content_hash
    assert n1.stipend_min == 30000
    assert n1.salary_min is None
    assert n1.canonical_key == compute_canonical_key(
        "Acme Technologies", "Backend Intern", "Bengaluru"
    )

    title_changed = RawJob(
        external_id=base.external_id,
        title="Backend Engineering Intern",
        company=base.company,
        location_raw=base.location_raw,
        description_html_or_text=base.description_html_or_text,
        apply_url=base.apply_url,
        raw_payload=base.raw_payload,
        posted_at_raw=base.posted_at_raw,
        deadline_raw=base.deadline_raw,
        deadline_source=base.deadline_source,
        salary_min=base.salary_min,
        salary_max=base.salary_max,
        currency=base.currency,
        compensation_period=base.compensation_period,
    )
    n3 = normalize_raw_job(title_changed)
    assert n3.content_hash != n1.content_hash


@respx.mock
async def test_adzuna_greenhouse_lever_adapters_and_redaction() -> None:
    """Verify verified API field mapping, pagination truncation flag, and 401 redaction."""
    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "count": 120,
                "results": [
                    {
                        "id": "az-1",
                        "title": "Software Engineer Intern",
                        "company": {"display_name": "Kaveri Labs"},
                        "location": {"display_name": "Whitefield, Bangalore"},
                        "description": "<p>React and TypeScript</p>",
                        "redirect_url": "https://www.adzuna.in/land/ad/az-1",
                        "created": "2026-12-01T10:00:00Z",
                        "salary_min": 420000,
                        "salary_max": 540000,
                        "salary_is_predicted": "1",
                    }
                ],
            },
        )
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/demo/jobs").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 9001,
                        "title": "Backend Engineer",
                        "company_name": "Demo Corp",
                        "location": {"name": "Hyderabad / Remote"},
                        "content": "&lt;p&gt;Go services&lt;/p&gt;",
                        "absolute_url": "https://boards.greenhouse.io/demo/jobs/9001",
                        "updated_at": "2026-12-03T10:00:00Z",
                        # Absent first_published must yield posted_at=None (never updated_at)
                        "first_published": None,
                        "application_deadline": "2026-12-25",
                    }
                ]
            },
        )
    )
    respx.get("https://api.lever.co/v0/postings/demolever").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "lv-1",
                    "text": "Full Stack Intern",
                    "hostedUrl": "https://jobs.lever.co/demolever/lv-1",
                    "applyUrl": "https://jobs.lever.co/demolever/lv-1/apply",
                    "country": "IN",
                    "workplaceType": "onsite",
                    "createdAt": 1757916149833,
                    "categories": {"commitment": "Intern", "location": "Bengaluru, India"},
                    "salaryRange": {
                        "currency": "INR",
                        "interval": "month",
                        "min": 35000,
                        "max": 45000,
                    },
                    "descriptionPlain": "Python & FastAPI",
                }
            ],
        )
    )

    async with httpx.AsyncClient() as client:
        az = AdzunaSource(
            client=client,
            app_id="app1234",
            app_key="secret_adzuna_xyz",
            queries=[{"what": "intern"}],
            results_per_page=1,
            max_pages=1,
            max_calls_per_run=5,
        )
        az_raw = dedupe_raw_jobs_by_external_id([item async for item in az.fetch()])
        assert len(az_raw) == 1
        assert az.last_fetch_complete is False  # count=120 truncated at max_pages=1
        assert "adzuna_pagination_truncated" in az.last_fetch_warnings
        az_norm = az.normalize(az_raw[0])
        assert az_norm.opportunity_type == "internship"
        assert az_norm.stipend_min == 420000  # raw annual figure stored without M5 conversion
        assert az_norm.compensation_period == "annual"
        assert az_norm.is_estimated is True
        assert az_norm.source_attribution == "Jobs by Adzuna"
        assert az_norm.posted_at == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

        gh = GreenhouseSource(client=client, board_token="demo")
        gh_raw = [item async for item in gh.fetch()]
        assert gh.last_fetch_complete is True
        gh_norm = gh.normalize(gh_raw[0])
        assert gh_norm.posted_at is None
        assert gh_norm.deadline == date(2026, 12, 25)
        assert gh_norm.deadline_source == "source_field"
        assert gh_norm.location == "Hyderabad"
        assert gh_norm.is_remote is True

        lv = LeverSource(client=client, site="demolever")
        lv_raw = [item async for item in lv.fetch()]
        assert lv.last_fetch_complete is True
        lv_norm = lv.normalize(lv_raw[0])
        assert lv_norm.opportunity_type == "internship"
        assert lv_norm.stipend_min == 35000
        assert lv_norm.compensation_period == "monthly"
        assert lv_norm.currency == "INR"
        assert lv_norm.country == "India"
        assert lv_norm.posted_at is not None


@respx.mock
async def test_circuit_breaker_and_http_error_secret_redaction() -> None:
    """Repeated upstream failures open breaker and never expose query credentials."""
    route = respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(401, json={"error": "unauthorized"})
    )
    breaker = SourceCircuitBreaker(failure_threshold=2)
    secrets = ("top_secret_key_555", "top_secret_id_555")

    async with httpx.AsyncClient() as client:
        for _ in range(2):
            with pytest.raises(JobSourceFetchError) as exc_info:
                await fetch_json_with_resilience(
                    client,
                    "https://api.adzuna.com/v1/api/jobs/in/search/1",
                    params={"app_id": "top_secret_id_555", "app_key": "top_secret_key_555"},
                    circuit_breaker=breaker,
                    max_retries=1,
                    extra_secrets=secrets,
                )
            assert "top_secret_key_555" not in str(exc_info.value)
            assert "top_secret_id_555" not in str(exc_info.value)

        assert breaker.opened is True
        with pytest.raises(CircuitBreakerOpenError):
            await fetch_json_with_resilience(
                client,
                "https://api.adzuna.com/v1/api/jobs/in/search/1",
                circuit_breaker=breaker,
            )
    assert route.call_count == 2


async def test_manual_csv_derives_deterministic_external_id_when_blank() -> None:
    """Omitting external_id produces identical SHA-256 external_ids across repeated reads."""
    csv_body = (
        "title,company,location,opportunity_type,description,apply_url,stipend_min,stipend_max\n"
        'Campus SDE Intern,Nimbus AI,"Bengaluru, India",internship,'
        "Build APIs,https://nimbus.example/careers/intern,30000,40000\n"
    )
    s1 = ManualCsvSource(csv_text=csv_body)
    s2 = ManualCsvSource(csv_text=csv_body)
    rows_1 = [s1.normalize(r) async for r in s1.fetch()]
    rows_2 = [s2.normalize(r) async for r in s2.fetch()]
    assert len(rows_1) == 1
    assert rows_1[0].external_id == rows_2[0].external_id
    assert len(rows_1[0].external_id) == 64
    assert rows_1[0].stipend_min == 30000
    assert rows_1[0].compensation_period == "monthly"
