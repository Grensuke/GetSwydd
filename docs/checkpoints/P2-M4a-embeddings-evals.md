# Milestone P2-M4a Checkpoint — Local ONNX Embeddings Benchmark & Quality Check

**Branch:** `p2/m4a-local-embeddings` (branched from `main` `5e2fb2e`)  
**Status:** **APPROVED (`p2-m4a-approved`)** — Hero reviewed the Top-15 spot check and locked **`BAAI/bge-small-en-v1.5` (`384`-d)**.  
**Database Schema State:** **Unchanged at P2-M4a close (`Vector(1536)` preserved; migration `0016` moves into P2-M4b).**

---

## 1. What Was Built

1. **Offline Pinned-Revision ONNX Embedder (`app/llm/local_embedder.py`):**
   - Added `fastembed==0.10.0` (`onnxruntime==1.32.0`, `huggingface-hub==2.7.0`, `tokenizers==0.23.3`) in [pyproject.toml](file:///c:/Users/STARK/Documents/GetSwydd/backend/pyproject.toml) / `uv.lock`.
   - Implemented [local_embedder.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/local_embedder.py) with explicit `PINNED_LOCAL_EMBEDDING_MODELS` metadata and `LocalEmbeddingClient` (L2-normalized vectors, `$0` cost telemetry, `asyncio.to_thread` offload, **no `GEMINI_TIER=free` block** since zero data leaves Hero's host).
   - Inspected `fastembed==0.10.0` `OnnxTextEmbedding` / `PooledEmbedding` and confirmed `query_embed()` / `passage_embed()` forward raw strings unchanged, so `format_text_for_local_model()` explicitly prepends asymmetric retrieval instructions (`"Represent this sentence for searching relevant passages: "` for `BAAI/bge-small-en-v1.5` queries; `"search_query: "` / `"search_document: "` for `nomic-ai/nomic-embed-text-v1.5-Q`).
   - Enforced Hugging Face commit SHA revision pinning (`get_pinned_model_dir`, `is_pinned_model_cached`, `ensure_pinned_model_cached`) + `local_files_only=True` fail-closed mode when model cache files are missing.
2. **Configuration, Router & Build Cache Command:**
   - Extended [config.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/core/config.py) and [.env.example](file:///c:/Users/STARK/Documents/GetSwydd/.env.example) with `embedding_provider` (default stays `"gemini"` until `0016` is cut), `local_embedding_model`, `local_embedding_revision`, `local_embedding_cache_dir` (gitignored in [.gitignore](file:///c:/Users/STARK/Documents/GetSwydd/.gitignore)), `local_embedding_local_files_only`, `local_embedding_threads`, and `local_embedding_batch_size`.
   - Updated [router.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/llm/router.py) to dispatch `embed()` cleanly to `LocalEmbeddingClient` when `embedding_provider == "local"` (preserving `FakeLLMClient` isolation in tests) and added `python -m app.cli fetch-embedding-model` ([cli.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/app/cli.py)) + `make fetch-embeddings` ([Makefile](file:///c:/Users/STARK/Documents/GetSwydd/Makefile)) so build/deploy stages bundle the pinned ONNX weights ahead of time.
3. **Evaluation & Live Read-Only Benchmark Tooling:**
   - Extended [match_eval.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/match_eval.py) with `--mode local` and `--local-model` (`all` benchmarks both candidates on LOPO CV blended AND pure deterministic `force_rerank=False` agreement + raw cosine grade separation).
   - Added read-only [embedding_benchmark.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/evals/embedding_benchmark.py) measuring real Windows CPU speed, WorkingSet RSS RAM delta, disk footprint, `276` unembedded jobs breakdown, correlation vs baseline, and Hero's Top-15 spot check with zero DB mutations.
   - Updated [P2-M4-plan.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/checkpoints/P2-M4-plan.md) and [research.md](file:///c:/Users/STARK/Documents/GetSwydd/docs/research.md) (§12).

---

## 2. Benchmark Results (`BAAI/bge-small-en-v1.5` vs `nomic-ai/nomic-embed-text-v1.5-Q`)

### 2.1 Pinned Models, Size, CPU Latency & RAM (`i5-12450H`, `23.7 GB` RAM, Windows 11, Offline Cache)

| Metric | **`BAAI/bge-small-en-v1.5`** *(Default Recommendation)* | **`nomic-ai/nomic-embed-text-v1.5-Q`** | `gemini-embedding-001` *(Synthetic Baseline)* |
|---|---|---|---|
| **License** | **MIT** | **Apache-2.0** | Proprietary Google API |
| **Vector Dim** | **`384`** | **`768`** | `1536` |
| **Max Context** | `512` tokens (`max_chars=1800`) | `8,192` tokens (`max_chars=2500`) | `2,048` tokens |
| **HF Repo & Pinned SHA** | `Qdrant/bge-small-en-v1.5-onnx-Q` `@ aa8f8b060edb00e03bfdd08813a2949946c8ba55` | `nomic-ai/nomic-embed-text-v1.5` `@ e9b6763023c676ca8431644204f50c2b100d9aab` | API (`GEMINI_TIER=free` blocks real users) |
| **Bundled Cache Disk Size** | **`64.29 MB`** | `131.84 MB` (`2.05x`) | `0 MB` local |
| **ONNX Cold Init Time** | **`666.2 ms`** (`670.3 ms` in LOPO run) | `734.1 ms` (`659.6 ms` in LOPO run) | N/A |
| **Encode Speed (Dev Jobs)** | **`50.27 ms/job`** (`2.73 s` for 27 passing; **`39.96 s`** projected for 795 jobs / **`26.1 s`** for 519 eligible) | `129.88 ms/job` (`7.08 s` for 27 passing; `103.25 s` projected for 795 jobs / `67.4 s` for 519 — **`2.58x` slower**) | Network rate-limited |
| **RSS RAM Impact** | `193.8 -> 343.8 MB` (**`+150.0 MB`**) | `239.0 -> 389.6 MB` (`+150.6 MB` incremental above loaded runtime) | Client only |
| **Synthetic `match_eval` LOPO Agreement (`force_rerank=True`)** | **`144/144 (100.0%)`**, margin **`90.45`**, `0` hallucinations | `144/144 (100.0%)`, margin `90.32`, `0` hallucinations | `144/144 (100.0%)`, margin `89.65`, `0` hallucinations |
| **Pure Det+Semantic `match_eval` (`force_rerank=False`)** | **`144/144 (100.0%)`**, margin **`94.13`** (`tuned: 0.35, 0.85, 0.65, 15.0`) | `144/144 (100.0%)`, margin `93.79` (`tuned: 0.35, 0.85, 0.65, 15.0`) | N/A |
| **Eval Cosine Gap (`G2 - G0`)** | **`0.0613`** (`0.7898` vs `0.7285`; range `0.5969–0.8468`) | `0.0567` (`0.7920` vs `0.7353`; range `0.6544–0.8366`) | N/A |

- **Benchmark Verdict:** **`BAAI/bge-small-en-v1.5`** matches or edges out `nomic-embed-text-v1.5-Q` on **every** quality metric (`90.45` vs `90.32` blended margin, `94.13` vs `93.79` deterministic margin, `0.0613` vs `0.0567` grade separation gap), uses **half** the vector width (`384` vs `768`) and disk footprint (`64.29 MB` vs `131.84 MB`), and runs **`2.58x` faster** on CPU (`50.27 ms/job` vs `129.88 ms/job`). Recommendation: lock **`BAAI/bge-small-en-v1.5`** (`384`-d) for migration `0016`.

### 2.2 What the `276` Unembedded Jobs Mean for Before/After Comparison
- Out of **`795`** active jobs in the dev DB, **`519`** carry Gemini `1536`-d vectors and **`276`** have `embedding IS NULL`.
- Querying `jobs JOIN job_sources` directly showed that **`276/276` (`100%`)** of the unembedded active rows already have `(eligibility_json->>'min_experience_years')::int >= 3` (`unemb_unenriched = 0`), which `JobRepository.list_jobs_pending_embedding()` intentionally skips because student/fresher feeds exclude `3+ yr` experience roles deterministically in `evaluate_job_filters()`.
- On Hero's own active profile (`profile_id = 4e33a052-5a12-4160-ab0a-a95144467593`), **`276/276` (`100%`)** failed `evaluate_job_filters()` with `opportunity_type_mismatch` (`passing_unembedded = 0`, `passing_embedded = 27`).
- **Key Finding:** Because `passing_unembedded = 0`, switching to local embeddings introduces **zero** previously-isolated senior/unembedded jobs into Hero's feed; the before/after ordering comparison over all `27` passing jobs is **100% apples-to-apples**. Equally important, Hero's active profile previously had **`had_profile_embedding = False`** due to `GEMINI_TIER=free` privacy blocking, so Hero's baseline ran pure skill-overlap (`semantic_score = NULL`), whereas local ONNX enables real hybrid scoring (`0.65 * skill + 0.35 * semantic`) for Hero with `$0` spend.

### 2.3 Ordering Correlation & Hero's Top-15 Manual Spot Check

- **Correlation Across All `27` Passing Jobs (Zero PII):**
  - `Baseline (skill-only) vs BGE-small`: **Spearman $\rho = 0.9252$**, **Kendall $\tau = 0.7826$**, **Top-10 Overlap = `8/10 (80.0%)`**, **Top-15 Overlap = `15/15 (100.0%)`** *(passes plan targets `Top-10 >= 70%`, `Spearman >= 0.75`)*.
  - `Baseline (skill-only) vs Nomic-Q`: Spearman $\rho = 0.8852$, Kendall $\tau = 0.7101$, Top-10 Overlap = `7/10 (70.0%)`, Top-15 Overlap = `15/15 (100.0%)`.
  - `BGE-small vs Nomic-Q`: **Spearman $\rho = 0.9600$**, Top-10 Overlap = `8/10 (80.0%)`, Top-15 Overlap = `15/15 (100.0%)`.

- **Hero Top-15 Spot Check (`BAAI/bge-small-en-v1.5` Hybrid `candidate_score` Order):**
  1. `#01` (`base=#03`, `nomic=#01`) **Associate Software Development Engineer (SDE) Intern @ Hevodata** (`lever:hevodata`) — `skill=40.0`, `base=49.0`, `bge=60.14 (sem=71.83)`, `nomic=62.34 (sem=78.12)`, matched `['REST APIs', 'Java', 'Python', 'Data Structures & Algorithms']`
  2. `#02` (`base=#01`, `nomic=#02`) **Web Development Intern @ Compensation** (`user_capture`) — `skill=50.0`, `base=54.0`, `bge=56.83 (sem=58.09)`, `nomic=60.79 (sem=69.41)`, matched `['HTML', 'CSS', 'JavaScript']`
  3. `#03` (`base=#04`, `nomic=#04`) **Machine Learning Intern @ Enterpret** (`greenhouse:enterpret`) — `skill=44.44`, `base=48.44`, `bge=56.81 (sem=68.36)`, `nomic=60.55 (sem=79.05)`, matched `['Machine Learning', 'Python', 'Large Language Models', 'Prompt Engineering']`
  4. `#04` (`base=#05`, `nomic=#03`) **SDE Intern - Frontend @ CloudSEK** (`greenhouse:cloudsek`) — `skill=38.46`, `base=47.46`, `bge=56.42 (sem=64.05)`, `nomic=60.75 (sem=76.44)`, matched `['Machine Learning', 'JavaScript', 'React', 'CSS', 'HTML']`
  5. `#05` (`base=#02`, `nomic=#05`) **Software Engineer (UI) - Winter Intern @ Rubrik** (`adzuna_in`) — `skill=65.0`, `base=50.0`, `bge=50.0 (sem=67.51)`, `nomic=50.0 (sem=69.09)` *(sparse cap 50.0 preserved)*, matched `['Machine Learning', 'Large Language Models']`
  6. `#06` (`base=#09`, `nomic=#06`) **Software Engineer, Intern @ Wayground** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=50.0 (sem=73.38)`, `nomic=49.27 (sem=68.63)`
  7. `#07` (`base=#13`, `nomic=#10`) **Software QA Intern @ India’s first online school** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=49.04 (sem=67.96)`, `nomic=48.49 (sem=66.40)`
  8. `#08` (`base=#12`, `nomic=#08`) **Software Developer Intern @ India’s first online school** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=48.70 (sem=67.01)`, `nomic=48.67 (sem=66.91)`
  9. `#09` (`base=#06`, `nomic=#13`) **Intern @ GE HealthCare** (`adzuna_in`) — `skill=35.0`, `base=39.0`, `bge=48.41 (sem=61.90)`, `nomic=46.59 (sem=56.69)`, matched `['Next.js']`
  10. `#10` (`base=#07`, `nomic=#14`) **Software Development Engineer- Intern @ Greenland Investment Management** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=47.38 (sem=63.23)`, `nomic=45.53 (sem=57.93)`
  11. `#11` (`base=#08`, `nomic=#07`) **Software Engineer - Intern @ Q2 Software** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=45.72 (sem=58.48)`, `nomic=48.86 (sem=67.46)`
  12. `#12` (`base=#14`, `nomic=#09`) **Security Engineer Intern @ Fampay** (`lever:fampay`) — `skill=28.57`, `base=32.57`, `bge=44.55 (sem=62.79)`, `nomic=48.57 (sem=74.28)`, matched `['Postman', 'Python', 'Java', 'JavaScript']`
  13. `#13` (`base=#10`, `nomic=#11`) **Quality Assurance Intern – Hardware & Software Testing @ ID Tech Solutions Pvt Ltd** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=43.40 (sem=51.86)`, `nomic=47.01 (sem=62.17)`
  14. `#14` (`base=#15`, `nomic=#12`) **Product Specialist - Intern @ CloudSEK** (`greenhouse:cloudsek`) — `skill=25.0`, `base=29.0` *(formerly `< 30.0` cutoff)*, `bge=42.49 (sem=63.55)`, `nomic=46.92 (sem=76.20)`, matched `['Machine Learning', 'Prompt Engineering']`
  15. `#15` (`base=#11`, `nomic=#15`) **IBM Research/Research Software - Intern @ IBM** (`adzuna_in`) — `skill=25.0`, `base=34.0`, `bge=42.14 (sem=48.25)`, `nomic=44.69 (sem=55.54)`

*(Qualitative observation: full-JD SWE/ML/Frontend roles at Hevodata, Enterpret, and CloudSEK cleanly lead the top 4 with high semantic relevance `64–72`; thin Adzuna snippets stay properly capped at `<= 50.0`.)*

---

## 3. Verification Executed (Real Results)

- `.\.venv\Scripts\ruff.exe check app tests evals`: **`All checks passed!`**
- `.\.venv\Scripts\ruff.exe format --check app tests evals`: **`192 files already formatted`**
- `.\.venv\Scripts\mypy.exe app tests evals`: **`Success: no issues found in 184 source files`**
- `.\.venv\Scripts\pytest.exe -v`: **`233 passed, 0 failed`** (`4` pre-existing `httpx` cookie warnings) in **`338.98s (0:05:38)`** — includes `6` new tests in [test_p2_m4a_local_embedder.py](file:///c:/Users/STARK/Documents/GetSwydd/backend/tests/unit/test_p2_m4a_local_embedder.py) plus all existing unit and Docker Postgres integration suites.
- `.\.venv\Scripts\python.exe -m evals.run_eval --mode synthetic --split all`: **`16/16` cases passed** (`0` leaks; contact accuracy `100.0%`, post-filter skill P/R `0.988 / 1.000`).
- `.\.venv\Scripts\python.exe -m evals.match_eval --mode fake`: **`144/144 (100.0%)`**, margin `80.53`, `0` hallucinations.
- `.\.venv\Scripts\python.exe -m evals.match_eval --mode embed_live` (synthetic only): **`144/144 (100.0%)`**, margin `89.65`, `0` hallucinations.
- `.\.venv\Scripts\python.exe -m evals.match_eval --mode local --local-model all`: **Both `BAAI/bge-small-en-v1.5` and `nomic-ai/nomic-embed-text-v1.5-Q` scored `144/144 (100.0%)`** on both blended and deterministic-only (`force_rerank=False`) LOPO CV, `0` hallucinations.
- `.\.venv\Scripts\python.exe -m evals.embedding_benchmark`: Completed read-only with real Windows CPU timing/RSS and Hero's Top-15 spot check above.

---

## 4. Next Step Gate (Waiting for Hero's Decision Before `0016` / `P2-M4b`)

1. Confirm locking **`BAAI/bge-small-en-v1.5` (`384` dims, `MIT`, pinned SHA `aa8f8b060edb00e03bfdd08813a2949946c8ba55`, `job_embed_text_max_chars = 1800`)** based on the benchmark above.
2. Once confirmed, `P2-M4b` will:
   - Cut migration **`0016`** (`Vector(1536) -> Vector(384)` with lossless `embedding_legacy_1536` rollback), run local re-embed of the active eligible jobs & Hero's profile (`~26s` total, `$0` API spend), verify `alembic downgrade`/`upgrade` and live UI `/dashboard`, then build **`0017`** (`application_answers` + `applications` + `application_approval_logs` with `event_type`, HMAC-SHA256 digest, DB append-only trigger preserving cascade deletion, and undo event) + `/settings` card + `/jobs/[id]` Apply Kit checklist with copy buttons and `"Mark as applied"` (`0` LLM calls).
