"""Local CPU ONNX embedding provider using FastEmbed with pinned HF revisions."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from huggingface_hub import snapshot_download

from app.core.config import Settings
from app.llm.base import (
    EmbeddingResult,
    LLMCallContext,
    LLMUpstreamError,
    LLMUsage,
)
from app.llm.gemini_client import l2_normalize_vector
from app.llm.rate_limit import estimate_tokens


@dataclass(frozen=True, slots=True)
class LocalEmbeddingSpec:
    """Verified metadata, pinned HF commit SHA, and task prefixes for a local model."""

    model_name: str
    hf_repo: str
    default_revision: str
    dimension: int
    license_id: str
    max_tokens: int
    recommended_max_chars: int
    model_file: str
    allow_patterns: tuple[str, ...]
    query_prefix: str
    document_prefix: str


PINNED_LOCAL_EMBEDDING_MODELS: dict[str, LocalEmbeddingSpec] = {
    "BAAI/bge-small-en-v1.5": LocalEmbeddingSpec(
        model_name="BAAI/bge-small-en-v1.5",
        hf_repo="Qdrant/bge-small-en-v1.5-onnx-Q",
        default_revision="aa8f8b060edb00e03bfdd08813a2949946c8ba55",
        dimension=384,
        license_id="MIT",
        max_tokens=512,
        recommended_max_chars=1_800,
        model_file="model_optimized.onnx",
        allow_patterns=(
            "config.json",
            "model_optimized.onnx",
            "ort_config.json",
            "special_tokens_map.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "vocab.txt",
        ),
        query_prefix="Represent this sentence for searching relevant passages: ",
        document_prefix="",
    ),
    "nomic-ai/nomic-embed-text-v1.5-Q": LocalEmbeddingSpec(
        model_name="nomic-ai/nomic-embed-text-v1.5-Q",
        hf_repo="nomic-ai/nomic-embed-text-v1.5",
        default_revision="e9b6763023c676ca8431644204f50c2b100d9aab",
        dimension=768,
        license_id="Apache-2.0",
        max_tokens=8192,
        recommended_max_chars=2_500,
        model_file="onnx/model_quantized.onnx",
        allow_patterns=(
            "config.json",
            "onnx/model_quantized.onnx",
            "special_tokens_map.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "vocab.txt",
        ),
        query_prefix="search_query: ",
        document_prefix="search_document: ",
    ),
}

_REQUIRED_COMMON_FILES: tuple[str, ...] = ("config.json", "tokenizer.json")
_REVISION_MARKER = ".pinned_revision"
_BACKEND_CACHE_LOCK = threading.Lock()
_BACKEND_CACHE: dict[tuple[str, str, int], SyncTextEmbedderProtocol] = {}


class SyncTextEmbedderProtocol(Protocol):
    """Minimal synchronous embedding backend matching fastembed.TextEmbedding.embed."""

    def embed(
        self,
        documents: str | Sequence[str],
        batch_size: int = 256,
        parallel: int | None = None,
        **kwargs: Any,
    ) -> Any:
        """Yield embedding vectors for the given input strings."""
        ...


def resolve_local_model_spec(model_name: str) -> LocalEmbeddingSpec:
    """Return pinned model metadata or raise LLMUpstreamError for unapproved models."""
    spec = PINNED_LOCAL_EMBEDDING_MODELS.get(model_name)
    if spec is None:
        supported = ", ".join(sorted(PINNED_LOCAL_EMBEDDING_MODELS))
        raise LLMUpstreamError(
            f"Unsupported local embedding model {model_name!r}. Approved: {supported}."
        )
    return spec


def _cache_slug(model_name: str) -> str:
    return model_name.replace("/", "--")


def get_pinned_model_dir(
    *,
    cache_dir: str | Path,
    model_name: str,
    revision: str | None = None,
) -> Path:
    """Compute the deterministic local directory holding one pinned model revision."""
    spec = resolve_local_model_spec(model_name)
    effective_rev = (revision or spec.default_revision).strip()
    if len(effective_rev) < 7:
        raise LLMUpstreamError(
            f"Local embedding revision for {model_name!r} must be a pinned commit SHA."
        )
    return Path(cache_dir).expanduser().resolve() / _cache_slug(spec.model_name) / effective_rev


def is_pinned_model_cached(model_dir: Path, spec: LocalEmbeddingSpec) -> bool:
    """Verify all required ONNX + tokenizer files + matching revision marker exist locally."""
    if not model_dir.is_dir():
        return False
    for rel in (*_REQUIRED_COMMON_FILES, spec.model_file):
        path = model_dir / rel
        if not path.is_file() or path.stat().st_size <= 0:
            return False
    marker = model_dir / _REVISION_MARKER
    return marker.is_file()


def ensure_pinned_model_cached(
    *,
    model_name: str,
    cache_dir: str | Path,
    revision: str | None = None,
    local_files_only: bool = False,
) -> Path:
    """Resolve a pinned model snapshot directory, downloading only when allowed."""
    spec = resolve_local_model_spec(model_name)
    effective_rev = (revision or spec.default_revision).strip()
    target_dir = get_pinned_model_dir(
        cache_dir=cache_dir,
        model_name=spec.model_name,
        revision=effective_rev,
    )
    if is_pinned_model_cached(target_dir, spec):
        return target_dir

    if local_files_only:
        raise LLMUpstreamError(
            f"Pinned local embedding cache missing for {spec.model_name}@{effective_rev} "
            f"at {target_dir}. Run `python -m app.cli fetch-embedding-model` before startup."
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        snapshot_download(
            repo_id=spec.hf_repo,
            revision=effective_rev,
            local_dir=str(target_dir),
            allow_patterns=list(spec.allow_patterns),
        )
    except Exception as exc:
        raise LLMUpstreamError(
            f"Failed downloading pinned embedding model {spec.model_name}@{effective_rev}: "
            f"{type(exc).__name__}"
        ) from exc

    (target_dir / _REVISION_MARKER).write_text(
        f"{spec.hf_repo}@{effective_rev}\n", encoding="utf-8"
    )
    if not is_pinned_model_cached(target_dir, spec):
        raise LLMUpstreamError(
            f"Downloaded snapshot at {target_dir} is missing required file {spec.model_file}."
        )
    return target_dir


def format_text_for_local_model(
    text: str,
    *,
    spec: LocalEmbeddingSpec,
    task_type: str,
) -> str:
    """Apply explicit asymmetric retrieval prefix because fastembed forwards raw text."""
    cleaned = text.strip()
    prefix = spec.query_prefix if task_type == "RETRIEVAL_QUERY" else spec.document_prefix
    if prefix and not cleaned.startswith(prefix):
        return f"{prefix}{cleaned}"
    return cleaned


def _build_fastembed_backend(
    spec: LocalEmbeddingSpec,
    *,
    model_dir: Path,
    threads: int,
) -> SyncTextEmbedderProtocol:
    from fastembed import TextEmbedding

    return TextEmbedding(
        model_name=spec.model_name,
        specific_model_path=str(model_dir),
        threads=max(1, threads),
        cuda=False,
    )


class LocalEmbeddingClient:
    """Offline ONNX CPU embedder producing L2-normalized vectors without external API calls."""

    provider_name = "local"

    def __init__(
        self,
        settings: Settings,
        *,
        model_name: str | None = None,
        revision: str | None = None,
        backend_override: SyncTextEmbedderProtocol | None = None,
    ) -> None:
        self._settings = settings
        effective_model = model_name or settings.local_embedding_model
        self._spec = resolve_local_model_spec(effective_model)
        self._revision = (
            revision
            or (
                settings.local_embedding_revision
                if effective_model == settings.local_embedding_model
                else self._spec.default_revision
            )
        ).strip()
        self._backend = backend_override
        self._init_lock = threading.Lock()
        self._model_dir: Path | None = None

    @property
    def spec(self) -> LocalEmbeddingSpec:
        """Return resolved pinned local embedding model specification."""
        return self._spec

    @property
    def revision(self) -> str:
        """Return pinned Hugging Face commit SHA for this embedder."""
        return self._revision

    def _get_or_init_backend(self) -> SyncTextEmbedderProtocol:
        if self._backend is not None:
            return self._backend
        with self._init_lock:
            if self._backend is not None:
                return self._backend
            model_dir = ensure_pinned_model_cached(
                model_name=self._spec.model_name,
                cache_dir=self._settings.local_embedding_cache_dir,
                revision=self._revision,
                local_files_only=self._settings.local_embedding_local_files_only,
            )
            self._model_dir = model_dir
            threads = max(1, self._settings.local_embedding_threads)
            cache_key = (self._spec.model_name, str(model_dir), threads)
            with _BACKEND_CACHE_LOCK:
                cached = _BACKEND_CACHE.get(cache_key)
                if cached is None:
                    cached = _build_fastembed_backend(
                        self._spec,
                        model_dir=model_dir,
                        threads=threads,
                    )
                    _BACKEND_CACHE[cache_key] = cached
            self._backend = cached
            return self._backend

    def warmup_sync(self) -> Path | None:
        """Preload cache & ONNX session synchronously; returns resolved local model dir."""
        self._get_or_init_backend()
        return self._model_dir

    def _embed_sync(
        self,
        formatted_texts: Sequence[str],
    ) -> list[list[float]]:
        backend = self._get_or_init_backend()
        raw_iter = backend.embed(
            list(formatted_texts),
            batch_size=max(1, self._settings.local_embedding_batch_size),
        )
        normalized: list[list[float]] = []
        for raw_vec in raw_iter:
            vec_list = [float(x) for x in raw_vec]
            if len(vec_list) != self._spec.dimension:
                raise LLMUpstreamError(
                    f"Local embedder {self._spec.model_name} produced dim={len(vec_list)}, "
                    f"expected {self._spec.dimension}."
                )
            normalized.append(l2_normalize_vector(vec_list))
        return normalized

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        """Embed texts locally on CPU with L2 normalization and zero API cost."""
        del ctx  # Local CPU inference never transmits user data externally.
        if not texts:
            return EmbeddingResult(
                vectors=[],
                provider=self.provider_name,
                model=self._spec.model_name,
                dimension=self._spec.dimension,
                usage=LLMUsage(),
            )

        formatted = [
            format_text_for_local_model(t, spec=self._spec, task_type=task_type) for t in texts
        ]
        started = time.monotonic()
        vectors = await asyncio.to_thread(self._embed_sync, formatted)
        latency_ms = max(1, int((time.monotonic() - started) * 1000))
        if len(vectors) != len(texts):
            raise LLMUpstreamError(
                f"Local embedder returned {len(vectors)} vectors for {len(texts)} inputs."
            )
        est_input = sum(
            estimate_tokens(t, chars_per_token=self._settings.llm_chars_per_token_estimate)
            for t in texts
        )
        return EmbeddingResult(
            vectors=vectors,
            provider=self.provider_name,
            model=self._spec.model_name,
            dimension=self._spec.dimension,
            usage=LLMUsage(
                input_tokens=est_input,
                output_tokens=0,
                latency_ms=latency_ms,
                estimated_cost_usd=Decimal("0"),
            ),
        )
