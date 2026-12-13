"""Unit tests for P2-M1 SourcePolicy enforcement, priority rank, and normalization origin fields."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import Settings
from app.core.errors import PolicyViolationError
from app.jobs.models import RawJob, get_source_priority
from app.jobs.normalize import normalize_raw_job
from app.jobs.policy import SourcePolicy
from app.jobs.sources.adzuna import AdzunaSource
from app.jobs.sources.manual_csv import ManualCsvSource


def test_source_policy_unstop_refuses_public_fetch_and_public_api_with_reasons() -> None:
    policy = SourcePolicy.load(Settings())

    allowed = policy.require("unstop", "user_capture")
    assert allowed.origin == "user_capture"
    assert allowed.default_source_label == "Source: Unstop"
    assert allowed.sharing == "none"

    with pytest.raises(PolicyViolationError) as fetch_exc:
        policy.require("unstop", "public_fetch")
    assert "JS-only" in str(fetch_exc.value)
    assert isinstance(fetch_exc.value.details, dict)
    assert "JS-only" in str(fetch_exc.value.details.get("reason", ""))

    with pytest.raises(PolicyViolationError) as api_exc:
        policy.require("unstop", "public_api")
    assert "/api/v2/public/" in str(api_exc.value)
    assert "Disallow: /api/*" in str(api_exc.value)


@pytest.mark.parametrize("blocked_source", ["internshala", "naukri", "linkedin"])
@pytest.mark.parametrize(
    "method",
    ["official_api", "public_fetch", "public_api", "user_capture", "manual_csv"],
)
def test_source_policy_blocks_all_methods_for_excluded_platforms(
    blocked_source: str,
    method: str,
) -> None:
    policy = SourcePolicy.load(Settings())
    with pytest.raises(PolicyViolationError):
        policy.require(blocked_source, method)


def test_source_policy_refuses_unlisted_source_unlisted_method_and_kill_switch(
    tmp_path: Path,
) -> None:
    policy = SourcePolicy.load(Settings(), disabled_sources=["greenhouse"])

    with pytest.raises(PolicyViolationError) as unknown_exc:
        policy.require("random_aggregator", "official_api")
    assert unknown_exc.value.code == "SOURCE_POLICY_VIOLATION"

    with pytest.raises(PolicyViolationError):
        policy.require("adzuna_in", "public_fetch")

    with pytest.raises(PolicyViolationError) as killed_exc:
        policy.require("greenhouse:stripe", "official_api")
    assert "kill switch" in str(killed_exc.value).lower()

    # Board names map cleanly for allowed official boards when kill switch is off
    active_policy = SourcePolicy.load(Settings())
    assert active_policy.require("greenhouse:stripe", "official_api").origin == "official_api"
    assert active_policy.require("lever:paytm", "official_api").origin == "official_api"
    assert active_policy.require("adzuna_in", "official_api").default_source_label == (
        "Jobs by Adzuna"
    )
    assert active_policy.require("manual_csv", "manual_csv").sharing == "minimal_facts"
    assert active_policy.require("user_capture", "user_capture").default_source_label == (
        "Added by you"
    )
    del tmp_path


@pytest.mark.asyncio
async def test_adapters_enforce_source_policy_when_killed() -> None:
    import httpx

    killed_policy = SourcePolicy.load(Settings(), disabled_sources=["manual_csv", "adzuna"])
    async with httpx.AsyncClient() as client:
        adzuna = AdzunaSource(
            client=client,
            app_id="id",
            app_key="key",
            queries=[{"what": "intern"}],
            source_policy=killed_policy,
        )
        with pytest.raises(PolicyViolationError):
            async for _ in adzuna.fetch():
                pass

    csv_src = ManualCsvSource(
        csv_text="title,company,apply_url\nBackend Intern,Acme,https://example.com/1\n",
        source_policy=killed_policy,
    )
    with pytest.raises(PolicyViolationError):
        async for _ in csv_src.fetch():
            pass


def test_source_priority_and_normalization_origin_labels() -> None:
    assert get_source_priority("greenhouse") == 40
    assert get_source_priority("lever") == 35
    assert get_source_priority("unstop") == 30
    assert get_source_priority("manual_csv") == 25
    assert get_source_priority("adzuna") == 10
    assert get_source_priority("user_capture") == 0

    raw_csv = RawJob(
        external_id="csv-1",
        title="Backend Intern",
        company="Campus Corp",
        location_raw="Bengaluru",
        description_html_or_text="FastAPI internship in Bengaluru.",
        apply_url="https://campus.example.edu/apply/1",
        raw_payload={},
        source_attribution="Placement Cell",
    )
    csv_adapter = ManualCsvSource()
    norm_csv = csv_adapter.normalize(raw_csv)
    assert norm_csv.origin == "manual_csv"
    assert norm_csv.source_label is None
    assert norm_csv.source_attribution == "Placement Cell"

    norm_capture = normalize_raw_job(
        RawJob(
            external_id="cap-1",
            title="Frontend Intern",
            company="Unstop Partner",
            location_raw="Bengaluru",
            description_html_or_text="React internship.",
            apply_url="https://unstop.com/internships/frontend-intern-123",
            raw_payload={},
            origin="user_capture",
            source_label="Source: Unstop",
        ),
        default_origin="user_capture",
    )
    assert norm_capture.origin == "user_capture"
    assert norm_capture.source_label == "Source: Unstop"
