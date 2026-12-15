"""Unit tests for P2-M4a LocalEmbeddingClient, revision pinning, and offline routing."""

from __future__ import annotations

import math
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from app.core.config import Settings
from app.llm.base import LLMCallContext, LLMUpstreamError
from app.llm.fake_client import FakeLLMClient
from app.llm.local_embedder import (
    PINNED_LOCAL_EMBEDDING_MODELS,
    LocalEmbeddingClient,
    format_text_for_local_model,
    get_pinned_model_dir,
    is_pinned_model_cached,
    resolve_local_model_spec,
)
from app.llm.privacy import LLMPrivacyContext
from app.llm.router import LLMRouter


class _FakeSyncBackend:
    """In-memory fake matching fastembed.TextEmbedding.embed without downloading weights."""

    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.calls: list[list[str]] = []

    def embed(
        self,
        documents: str | Sequence[str],
        batch_size: int = 256,
        parallel: int | None = None,
        **kwargs: Any,
    ) -> list[list[float]]:
        del batch_size, parallel, kwargs
        docs = [documents] if isinstance(documents, str) else list(documents)
        self.calls.append(docs)
        out: list[list[float]] = []
        for idx, doc in enumerate(docs):
            vec = [0.0] * self.dim
            vec[idx % self.dim] = 3.0
            vec[(idx + 1) % self.dim] = 4.0
            if "Represent this sentence" in doc or "search_query:" in doc:
                vec[0] += 1.0
            out.append(vec)
        return out


def test_resolve_local_model_spec_rejects_unknown_model() -> None:
    """Only explicitly approved pinned local models are permitted."""
    bge = resolve_local_model_spec("BAAI/bge-small-en-v1.5")
    nomic = resolve_local_model_spec("nomic-ai/nomic-embed-text-v1.5-Q")
    assert bge.dimension == 384
    assert bge.license_id == "MIT"
    assert nomic.dimension == 768
    assert nomic.license_id == "Apache-2.0"

    with pytest.raises(LLMUpstreamError):
        resolve_local_model_spec("some-unapproved/model")


def test_format_text_for_local_model_applies_asymmetric_prefixes() -> None:
    """Queries and documents receive exact model-specific task prefixes without duplication."""
    bge = PINNED_LOCAL_EMBEDDING_MODELS["BAAI/bge-small-en-v1.5"]
    q_text = format_text_for_local_model("Python backend", spec=bge, task_type="RETRIEVAL_QUERY")
    assert q_text.startswith("Represent this sentence for searching relevant passages: ")
    assert format_text_for_local_model(q_text, spec=bge, task_type="RETRIEVAL_QUERY") == q_text
    assert format_text_for_local_model("Python job", spec=bge, task_type="RETRIEVAL_DOCUMENT") == (
        "Python job"
    )

    nomic = PINNED_LOCAL_EMBEDDING_MODELS["nomic-ai/nomic-embed-text-v1.5-Q"]
    assert format_text_for_local_model("Python", spec=nomic, task_type="RETRIEVAL_QUERY") == (
        "search_query: Python"
    )
    assert format_text_for_local_model(
        "Python job", spec=nomic, task_type="RETRIEVAL_DOCUMENT"
    ) == ("search_document: Python job")


def test_local_files_only_fails_closed_when_cache_missing(tmp_path: Path) -> None:
    """Offline mode raises LLMUpstreamError instead of contacting HuggingFace when uncached."""
    settings = Settings(
        _env_file=None,
        embedding_provider="local",
        local_embedding_model="BAAI/bge-small-en-v1.5",
        local_embedding_cache_dir=str(tmp_path),
        local_embedding_local_files_only=True,
    )
    client = LocalEmbeddingClient(settings)
    with pytest.raises(LLMUpstreamError, match="Pinned local embedding cache missing"):
        client.warmup_sync()


def test_is_pinned_model_cached_validates_required_files(tmp_path: Path) -> None:
    """Pinned model directory requires config, tokenizer, onnx weight, and revision marker."""
    spec = PINNED_LOCAL_EMBEDDING_MODELS["BAAI/bge-small-en-v1.5"]
    model_dir = get_pinned_model_dir(
        cache_dir=tmp_path,
        model_name=spec.model_name,
        revision=spec.default_revision,
    )
    model_dir.mkdir(parents=True)
    for rel in ("config.json", "tokenizer.json", spec.model_file):
        (model_dir / rel).write_text("ok", encoding="utf-8")
    assert not is_pinned_model_cached(model_dir, spec)
    (model_dir / ".pinned_revision").write_text(spec.default_revision, encoding="utf-8")
    assert is_pinned_model_cached(model_dir, spec)


@pytest.mark.asyncio
async def test_local_embedding_client_normalizes_and_bypasses_gemini_privacy_gate(
    tmp_path: Path,
) -> None:
    """Real non-owner user data embeds locally with L2=1.0 even while GEMINI_TIER=free."""
    settings = Settings(
        _env_file=None,
        gemini_tier="free",
        embedding_provider="local",
        local_embedding_model="BAAI/bge-small-en-v1.5",
        local_embedding_cache_dir=str(tmp_path),
    )
    fake_backend = _FakeSyncBackend(dim=384)
    client = LocalEmbeddingClient(settings, backend_override=fake_backend)

    ctx = LLMCallContext(
        purpose="profile_embed",
        prompt_version="embedding_v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False),
        max_output_tokens=0,
        estimated_reasoning_tokens=0,
    )
    res = await client.embed(
        texts=["BTech CSE Python FastAPI"], ctx=ctx, task_type="RETRIEVAL_QUERY"
    )

    assert res.provider == "local"
    assert res.model == "BAAI/bge-small-en-v1.5"
    assert res.dimension == 384
    assert res.usage.estimated_cost_usd == Decimal("0")
    assert len(res.vectors) == 1
    assert len(res.vectors[0]) == 384
    norm = math.sqrt(sum(v * v for v in res.vectors[0]))
    assert math.isclose(norm, 1.0, rel_tol=1e-5, abs_tol=1e-5)
    assert fake_backend.calls[0][0].startswith(
        "Represent this sentence for searching relevant passages: "
    )


@pytest.mark.asyncio
async def test_llm_router_routes_to_local_embedder_when_enabled(tmp_path: Path) -> None:
    """LLMRouter uses LocalEmbeddingClient when EMBEDDING_PROVIDER=local and logs telemetry."""
    settings = Settings(
        _env_file=None,
        llm_primary_provider="groq",
        llm_fallback_provider="gemini",
        gemini_tier="free",
        embedding_provider="local",
        local_embedding_model="nomic-ai/nomic-embed-text-v1.5-Q",
        local_embedding_cache_dir=str(tmp_path),
    )
    fake_backend = _FakeSyncBackend(dim=768)
    local_client = LocalEmbeddingClient(settings, backend_override=fake_backend)
    profile_repo = AsyncMock()
    router = LLMRouter(
        settings,
        primary=FakeLLMClient(settings),
        profile_repo=profile_repo,
        embed_client=local_client,
    )
    ctx = LLMCallContext(
        purpose="job_embed",
        prompt_version="job_embed_v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False),
        max_output_tokens=0,
        estimated_reasoning_tokens=0,
    )
    out = await router.embed(texts=["Backend intern role"], ctx=ctx, task_type="RETRIEVAL_DOCUMENT")
    assert out.provider == "local"
    assert out.dimension == 768
    assert fake_backend.calls[0][0] == "search_document: Backend intern role"
    profile_repo.record_llm_call.assert_awaited_once()
    call_kw = profile_repo.record_llm_call.await_args.kwargs
    assert call_kw["provider"] == "local"
    assert call_kw["model"] == "nomic-ai/nomic-embed-text-v1.5-Q"
    assert call_kw["success"] is True
