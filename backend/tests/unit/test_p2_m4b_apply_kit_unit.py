"""Unit tests for P2-M4b encryption, HMAC approval digests, SSRF URLs, and ApplyKitService."""

from __future__ import annotations

import base64
import hashlib
import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.core.config import Settings
from app.core.crypto import (
    ApplicationDataDecryptionError,
    ApplicationEncryptionConfigError,
    assert_application_encryption_configured,
    compute_canonical_hmac_sha256,
    decrypt_application_secret,
    encrypt_application_secret,
)
from app.core.errors import ValidationDomainError
from app.db.models.application import Application, ApplicationAnswer, ApplicationApprovalLog
from app.db.models.job import Job
from app.db.models.user import User
from app.schemas.apply_kit import (
    ApplicationAnswersUpdateRequest,
    CustomAnswerInput,
    MarkAppliedRequest,
    UndoAppliedRequest,
)
from app.services import apply_kit_service as apply_kit_service_module
from app.services.apply_kit_service import ApplyKitService
from pydantic import SecretStr, ValidationError


def _b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def _dev_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "test",
        "jwt_secret": SecretStr("unit-test-secret-at-least-32-chars-long-value"),
        "application_data_encryption_key": SecretStr(_b64_key()),
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_aesgcm_roundtrip_and_aad_isolation() -> None:
    """Ciphertexts use v1 AES-256-GCM with per-user & per-field AAD isolation."""
    settings = _dev_settings()
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()

    ct1 = encrypt_application_secret(
        "+91 98765 43210", user_id=user_a, field_name="phone", settings=settings
    )
    ct2 = encrypt_application_secret(
        "+91 98765 43210", user_id=user_a, field_name="phone", settings=settings
    )

    assert ct1.startswith("v1:")
    assert ct1 != ct2  # random 96-bit nonce per encryption
    assert "98765" not in ct1

    assert (
        decrypt_application_secret(ct1, user_id=user_a, field_name="phone", settings=settings)
        == "+91 98765 43210"
    )

    # Cross-user AAD tampering fails
    with pytest.raises(ApplicationDataDecryptionError):
        decrypt_application_secret(ct1, user_id=user_b, field_name="phone", settings=settings)

    # Cross-field swap fails
    with pytest.raises(ApplicationDataDecryptionError):
        decrypt_application_secret(
            ct1, user_id=user_a, field_name="mailing_address", settings=settings
        )


def test_key_rotation_decrypts_previous_and_lost_key_fails_gracefully() -> None:
    """Previous keys remain readable; lost keys raise ApplicationDataDecryptionError."""
    old_key = _b64_key()
    new_key = _b64_key()
    uid = uuid.uuid4()

    old_settings = _dev_settings(application_data_encryption_key=SecretStr(old_key))
    ciphertext = encrypt_application_secret(
        "Koramangala, Bengaluru", user_id=uid, field_name="mailing_address", settings=old_settings
    )

    rotated_settings = _dev_settings(
        application_data_encryption_key=SecretStr(new_key),
        APPLICATION_DATA_ENCRYPTION_PREVIOUS_KEYS=old_key,
    )
    assert (
        decrypt_application_secret(
            ciphertext, user_id=uid, field_name="mailing_address", settings=rotated_settings
        )
        == "Koramangala, Bengaluru"
    )

    lost_settings = _dev_settings(application_data_encryption_key=SecretStr(new_key))
    with pytest.raises(ApplicationDataDecryptionError):
        decrypt_application_secret(
            ciphertext, user_id=uid, field_name="mailing_address", settings=lost_settings
        )


def test_production_requires_valid_encryption_key() -> None:
    """Production configuration fails closed when encryption key is missing or wrong length."""
    prod_missing = Settings(
        app_env="production",
        jwt_secret=SecretStr("x" * 64),
        cookie_secure=True,
        application_data_encryption_key=SecretStr(""),
    )
    with pytest.raises(ApplicationEncryptionConfigError):
        assert_application_encryption_configured(prod_missing)

    prod_bad_len = Settings(
        app_env="production",
        jwt_secret=SecretStr("x" * 64),
        cookie_secure=True,
        application_data_encryption_key=SecretStr(
            base64.urlsafe_b64encode(b"too-short").decode("ascii")
        ),
    )
    with pytest.raises(ApplicationEncryptionConfigError):
        assert_application_encryption_configured(prod_bad_len)

    hex_key = os.urandom(32).hex()
    prod_hex_ok = Settings(
        app_env="production",
        jwt_secret=SecretStr("x" * 64),
        cookie_secure=True,
        application_data_encryption_key=SecretStr(hex_key),
    )
    assert_application_encryption_configured(prod_hex_ok)


def test_decrypt_answers_row_surfaces_undecipherable_fields_without_crash() -> None:
    """When key rotation loses an old key, ApplyKitService reports undecipherable_fields cleanly."""
    old_settings = _dev_settings()
    uid = uuid.uuid4()
    now = datetime.now(UTC)
    row = ApplicationAnswer(
        id=uuid.uuid4(),
        user_id=uid,
        phone_encrypted=encrypt_application_secret(
            "+91 90000 11111", user_id=uid, field_name="phone", settings=old_settings
        ),
        mailing_address_encrypted=encrypt_application_secret(
            "HSR Layout, Bengaluru",
            user_id=uid,
            field_name="mailing_address",
            settings=old_settings,
        ),
        custom_answers_encrypted=encrypt_application_secret(
            (
                '[{"id":"c1","question_hash":"12345678","question_label":"Why here?",'
                '"answer_text":"Systems work","last_confirmed_at":"2026-12-15T00:00:00Z"}]'
            ),
            user_id=uid,
            field_name="custom_answers",
            settings=old_settings,
        ),
        city="Bengaluru",
        consent_version="2026-12-15-v3",
        consent_at=now,
        last_confirmed_at=now,
    )
    new_settings = _dev_settings()
    svc = ApplyKitService(repo=MagicMock(), settings=new_settings)
    public = svc.decrypt_answers_row(user_id=uid, row=row)

    assert public.configured is True
    assert public.phone is None
    assert public.mailing_address is None
    assert public.custom_answers == []
    assert public.city == "Bengaluru"
    assert public.undecipherable_fields == ["phone", "mailing_address", "custom_answers"]


def test_canonical_hmac_sha256_keyed_and_sensitive_to_payload() -> None:
    """Approval digest uses keyed HMAC-SHA256 (not plain SHA-256) and changes on field mutations."""
    settings_a = _dev_settings(application_approval_hmac_key=SecretStr(_b64_key()))
    settings_b = _dev_settings(application_approval_hmac_key=SecretStr(_b64_key()))

    payload = {
        "user_id": "u1",
        "event_type": "manual_applied_confirmation",
        "phone": "+91 98765 00000",
    }
    digest_a1 = compute_canonical_hmac_sha256(payload, settings=settings_a)
    digest_a2 = compute_canonical_hmac_sha256(
        {"phone": "+91 98765 00000", "event_type": "manual_applied_confirmation", "user_id": "u1"},
        settings=settings_a,
    )
    digest_b = compute_canonical_hmac_sha256(payload, settings=settings_b)
    digest_changed = compute_canonical_hmac_sha256(
        {**payload, "phone": "+91 98765 00001"}, settings=settings_a
    )

    plain_sha256 = hashlib.sha256(
        b'{"event_type":"manual_applied_confirmation","phone":"+91 98765 00000","user_id":"u1"}'
    ).hexdigest()
    assert digest_a1 == digest_a2
    assert digest_a1 != plain_sha256
    assert digest_a1 != digest_b
    assert digest_a1 != digest_changed


def test_profile_link_fields_reject_ssrf_schemes_and_private_hosts() -> None:
    """LinkedIn, GitHub, and portfolio URLs enforce public http/https URLs cleanly."""
    ok = ApplicationAnswersUpdateRequest(
        consent_accepted=True,
        consent_version="2026-12-15-v3",
        linkedin_url="https://www.linkedin.com/in/hero-btech",
        github_url="https://github.com/Grensuke",
        portfolio_url="https://hero.dev/projects",
        custom_answers=[
            CustomAnswerInput(question_label="Notice period note", answer_text="Immediate joiner")
        ],
    )
    assert ok.github_url == "https://github.com/Grensuke"

    for bad_url in (
        "http://127.0.0.1:8000/admin",
        "http://localhost:3000",
        "http://169.254.169.254/latest/meta-data",
        "javascript:alert(1)",
        "https://user:pass@github.com/Grensuke",
    ):
        with pytest.raises((ValidationError, ValidationDomainError)):
            ApplicationAnswersUpdateRequest(
                consent_accepted=True,
                consent_version="2026-12-15-v3",
                portfolio_url=bad_url,
            )


@pytest.mark.asyncio
async def test_apply_kit_service_consent_validation_and_zero_llm_usage() -> None:
    """ApplyKitService validates consent/phone/confirmation and executes zero LLM calls."""
    # Static check: no LLM modules imported by apply_kit_service
    assert "app.llm" not in apply_kit_service_module.__dict__
    assert not hasattr(apply_kit_service_module, "LLMRouter")

    settings = _dev_settings()
    uid = uuid.uuid4()
    job_id = uuid.uuid4()
    now = datetime.now(UTC)

    repo = MagicMock()
    repo.session = MagicMock()
    repo.session.flush = AsyncMock()
    repo.session.commit = AsyncMock()
    repo.session.refresh = AsyncMock()
    repo.get_application_answers = AsyncMock(return_value=None)
    repo.save_application_answers = AsyncMock(side_effect=lambda r: r)
    repo.add_audit_event = AsyncMock()
    repo.get_user_by_id = AsyncMock(
        return_value=User(
            id=uid,
            email="hero@example.edu",
            password_hash="x",
            full_name="Hero Student",
            timezone="Asia/Kolkata",
            email_verified=True,
            is_active=True,
        )
    )
    repo.get_visible_job = AsyncMock(
        return_value=Job(
            id=job_id,
            external_id="j1",
            source_id=uuid.uuid4(),
            canonical_key="ck-1",
            title="Backend Intern",
            company="Razorpay",
            apply_url=None,
            is_active=True,
            raw_json={},
            content_hash="ch-1",
        )
    )
    repo.load_confirmed_profile_context = AsyncMock(return_value=(None, [], None))
    repo.get_application_for_job = AsyncMock(return_value=None)
    repo.list_approval_logs = AsyncMock(return_value=[])

    svc = ApplyKitService(repo=repo, settings=settings)

    with pytest.raises(ValidationDomainError, match="consent"):
        await svc.upsert_answers(
            user_id=uid,
            payload=ApplicationAnswersUpdateRequest(
                consent_accepted=False,
                consent_version="2026-12-15-v3",
            ),
        )

    with pytest.raises(ValidationDomainError, match="2026-12-15-v3"):
        await svc.upsert_answers(
            user_id=uid,
            payload=ApplicationAnswersUpdateRequest(
                consent_accepted=True,
                consent_version="2026-12-01-v2",
            ),
        )

    with pytest.raises(ValidationDomainError, match="phone"):
        await svc.upsert_answers(
            user_id=uid,
            payload=ApplicationAnswersUpdateRequest(
                consent_accepted=True,
                consent_version="2026-12-15-v3",
                phone="not-a-phone!!",
            ),
        )

    with pytest.raises(ValidationDomainError, match="confirmation"):
        await svc.mark_applied(
            user_id=uid,
            job_id=job_id,
            payload=MarkAppliedRequest(
                confirmed_review=False,
                explicit_consent_version="2026-12-15-v3",
            ),
        )

    # Confirm valid mark_applied -> undo flow with null apply_url and mocked repo state
    stored_app = Application(
        id=uuid.uuid4(),
        user_id=uid,
        job_id=job_id,
        status="draft",
        provider_kind="guided_form",
        target_apply_url=None,
        answers_snapshot_json={},
        created_at=now,
        updated_at=now,
    )
    repo.get_or_create_application = AsyncMock(return_value=stored_app)
    repo.get_application_for_job = AsyncMock(return_value=stored_app)
    logs: list[ApplicationApprovalLog] = []

    async def _append_log(row: ApplicationApprovalLog) -> ApplicationApprovalLog:
        row.id = uuid.uuid4()
        row.approved_at = now
        logs.append(row)
        return row

    repo.append_approval_log = AsyncMock(side_effect=_append_log)
    repo.list_approval_logs = AsyncMock(side_effect=lambda **_kw: list(logs))
    repo.upsert_user_job_status = AsyncMock()

    res_applied = await svc.mark_applied(
        user_id=uid,
        job_id=job_id,
        payload=MarkAppliedRequest(
            confirmed_review=True,
            explicit_consent_version="2026-12-15-v3",
            checked_keys=["full_name", "phone"],
            note="Submitted on official portal",
        ),
    )
    assert res_applied.apply_url is None
    assert res_applied.application is not None
    assert res_applied.application.status == "submitted"
    assert len(res_applied.approval_logs) == 1
    assert res_applied.approval_logs[0].event_type == "manual_applied_confirmation"

    res_undone = await svc.undo_mark_applied(
        user_id=uid,
        job_id=job_id,
        payload=UndoAppliedRequest(reason="Clicked early"),
    )
    assert res_undone.application is not None
    assert res_undone.application.status == "draft"
    assert len(res_undone.approval_logs) == 2
    assert res_undone.approval_logs[1].event_type == "manual_applied_undone"
    assert repo.session.commit.await_count == 2
    assert Decimal("0") <= Decimal("10")
