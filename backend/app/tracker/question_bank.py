"""Deterministic per-skill and project-linked interview question bank fallback (HW-R3)."""

from __future__ import annotations

from app.schemas.tracker import InterviewQuestionPublic
from app.tailoring.facts import AtomicFactSet, ConfirmedFact

_SKILL_TEMPLATES: dict[str, tuple[str, str, list[str]]] = {
    "python": (
        (
            "In Python services you built ({ctx}), how do you manage async concurrency, "
            "type safety, and error handling?"
        ),
        "Verifies practical Python runtime knowledge backed by your confirmed work.",
        [
            "Async I/O vs threading trade-offs",
            "Type hints / Pydantic validation",
            "Timeout & exception boundaries",
        ],
    ),
    "fastapi": (
        (
            "Walk through how you structured dependency injection, request validation, "
            "and database sessions in FastAPI ({ctx})."
        ),
        "Tests production FastAPI backend architecture mentioned in your profile.",
        [
            "Dependency lifecycle",
            "Pydantic request/response schemas",
            "Async DB transaction scope",
        ],
    ),
    "postgresql": (
        (
            "For PostgreSQL schemas in {ctx}, how did you choose indexes, prevent race "
            "conditions, and debug slow queries?"
        ),
        "Assesses relational data modeling and concurrency control.",
        [
            "B-tree/GIN/partial indexes",
            "Row locks / atomic upserts",
            "EXPLAIN ANALYZE checks",
        ],
    ),
    "docker": (
        (
            "How did you containerize and test {ctx} with Docker, and what keeps local dev "
            "and production parity clean?"
        ),
        "Evaluates reproducible packaging and deployment discipline.",
        [
            "Multi-stage builds",
            "Environment variable separation",
            "Healthchecks & volume persistence",
        ],
    ),
    "react": (
        (
            "In your React work ({ctx}), how do you prevent unnecessary re-renders and "
            "manage server vs client UI state?"
        ),
        "Tests component state design and rendering performance.",
        [
            "Component boundaries",
            "Async loading/error states",
            "Form state & accessibility",
        ],
    ),
    "typescript": (
        ("How did strict TypeScript types help catch API or UI bugs early while building {ctx}?"),
        "Checks type-safe frontend/backend integration habits.",
        [
            "Generated OpenAPI types",
            "Discriminated unions",
            "Zero unsafe any casts",
        ],
    ),
    "next.js": (
        (
            "In Next.js ({ctx}), how do you decide between Server Components, client "
            "components, and API route proxies?"
        ),
        "Assesses App Router architecture and auth cookie handling.",
        [
            "SSR vs client hydration",
            "Auth cookie forwarding",
            "Metadata & bundle size",
        ],
    ),
    "node.js": (
        (
            "How did you structure middleware, rate limiting, and async error propagation "
            "in Node.js ({ctx})?"
        ),
        "Validates backend JS/TS runtime fundamentals.",
        [
            "Event loop non-blocking I/O",
            "Input validation middleware",
            "Structured error responses",
        ],
    ),
    "mongodb": (
        (
            "Why was MongoDB a good fit for {ctx}, and how did you design document schemas "
            "and indexes for query patterns?"
        ),
        "Tests NoSQL schema trade-offs and query design.",
        [
            "Embedding vs referencing",
            "Compound indexes",
            "Schema validation",
        ],
    ),
    "sql": (
        (
            "Describe a non-trivial SQL query or aggregation you wrote in {ctx} and how "
            "you verified correctness and latency."
        ),
        "Checks analytical and transactional SQL fluency.",
        [
            "Joins vs CTEs",
            "Index selectivity",
            "Pagination & NULL edge cases",
        ],
    ),
    "kubernetes": (
        (
            "How did you configure readiness probes, resource limits, and rollouts in "
            "Kubernetes ({ctx})?"
        ),
        "Tests container orchestration reliability knowledge.",
        [
            "Liveness vs readiness",
            "Rolling update strategy",
            "ConfigMap & Secret handling",
        ],
    ),
    "redis": (
        (
            "How did you use Redis in {ctx}, and how did you handle cache invalidation or "
            "key expiration?"
        ),
        "Evaluates caching patterns and consistency trade-offs.",
        [
            "TTL & eviction strategy",
            "Cache stampede prevention",
            "Fallback on cache miss",
        ],
    ),
    "machine learning": (
        (
            "How did you split data, avoid leakage, and pick an evaluation metric for "
            "your ML work in {ctx}?"
        ),
        "Verifies applied ML rigor rather than notebook accuracy alone.",
        [
            "Train/val/test hygiene",
            "Baseline comparison",
            "Precision/recall vs latency trade-off",
        ],
    ),
    "scikit-learn": (
        (
            "In scikit-learn pipelines ({ctx}), how did you handle preprocessing, "
            "cross-validation, and feature drift?"
        ),
        "Tests reproducible tabular ML engineering.",
        [
            "Pipeline + ColumnTransformer",
            "Cross-validation folds",
            "Inference artifact serialization",
        ],
    ),
    "pytorch": (
        (
            "Walk through training stability, batching, and validation evaluation in your "
            "PyTorch work ({ctx})."
        ),
        "Checks deep-learning engineering fundamentals.",
        [
            "Dataloader bottlenecks",
            "Loss & gradient checks",
            "Checkpoint evaluation",
        ],
    ),
    "rest apis": (
        (
            "How do you design idempotent endpoints, pagination, and clear 4xx/5xx error "
            "contracts in REST APIs ({ctx})?"
        ),
        "Assesses API design clarity for backend and full-stack roles.",
        [
            "Status code semantics",
            "Pagination & filtering",
            "Rate-limit & auth headers",
        ],
    ),
    "playwright": (
        (
            "How did you avoid flaky selectors and verify accessibility or layout "
            "regressions in Playwright ({ctx})?"
        ),
        "Tests reliable end-to-end QA engineering.",
        [
            "Role/testid locators",
            "Network determinism",
            "Axe/viewport checks",
        ],
    ),
    "aws": (
        (
            "Which AWS primitives did you use in {ctx}, and how did you scope IAM "
            "permissions to least privilege?"
        ),
        "Checks cloud fundamentals and security hygiene.",
        [
            "Least-privilege IAM",
            "Secrets management",
            "Cost & monitoring alarms",
        ],
    ),
    "git": (
        "Describe a tricky merge conflict or regression you debugged using Git history in {ctx}.",
        "Evaluates collaborative workflow and debugging.",
        [
            "Atomic commits",
            "Bisect/blame investigation",
            "Clean PR review hygiene",
        ],
    ),
}


def _short_ctx(fact: ConfirmedFact | None, fallback_title: str) -> str:
    if fact is None:
        return fallback_title
    title = str(fact.title or "").strip()
    if title and title.lower() not in {"profile summary", "confirmed skill"}:
        return title[:48]
    snippet = str(fact.text).strip().rstrip(".")
    return snippet[:48] if len(snippet) > 48 else snippet


def build_question_bank_prep(
    *,
    fact_set: AtomicFactSet,
    job_title: str,
    required_skills: list[str],
    preferred_skills: list[str],
    target_count: int = 8,
) -> list[InterviewQuestionPublic]:
    """Build 8-10 deterministic role-specific questions strictly citing confirmed fact_ids."""
    project_facts = [f for f in fact_set.facts if f.category == "project"]
    exp_facts = [f for f in fact_set.facts if f.category == "experience"]
    skill_facts = [f for f in fact_set.facts if f.category == "skill"]
    edu_facts = [f for f in fact_set.facts if f.category == "education"]
    anchor_facts = exp_facts + project_facts + skill_facts + edu_facts + list(fact_set.facts)

    if not anchor_facts:
        return []

    def _find_fact_for_skill(skill: str) -> ConfirmedFact:
        low = skill.strip().lower()
        for pool in (project_facts, exp_facts, skill_facts, anchor_facts):
            for f in pool:
                if low in f.text.lower() or low in f.title.lower():
                    return f
        return anchor_facts[0]

    questions: list[InterviewQuestionPublic] = []
    seen_questions: set[str] = set()

    ordered_skills = list(dict.fromkeys([*required_skills, *preferred_skills]))
    for sk in ordered_skills:
        if len(questions) >= target_count:
            break
        tpl = _SKILL_TEMPLATES.get(sk.strip().lower())
        fact = _find_fact_for_skill(sk)
        ctx = _short_ctx(fact, job_title)
        if tpl is not None:
            q_text, why, pts = tpl
            formatted = q_text.format(ctx=ctx)
        else:
            formatted = (
                f"For {job_title}, how did you apply {sk} in {ctx}, and what edge case "
                "forced you to rethink your initial implementation?"
            )
            why = f"Connects required role skill ({sk}) directly to your confirmed experience."
            pts = [
                f"Concrete trade-offs using {sk}",
                "Failure mode or edge case observed",
                "How you tested or verified the result",
            ]
        key = formatted.lower()
        if key not in seen_questions:
            seen_questions.add(key)
            questions.append(
                InterviewQuestionPublic(
                    question=formatted,
                    category="technical",
                    why_asked=why,
                    key_points=pts,
                    fact_ids=[fact.fact_id],
                    origin="question_bank",
                )
            )

    for fact in project_facts + exp_facts:
        if len(questions) >= 10:
            break
        if len(questions) >= target_count and len(questions) >= 8:
            break
        ctx = _short_ctx(fact, job_title)
        q_text = (
            f"Deep dive on {ctx}: what bottleneck or design constraint mattered most, "
            f"and how would you adapt that architecture for {job_title}?"
        )
        if q_text.lower() not in seen_questions:
            seen_questions.add(q_text.lower())
            questions.append(
                InterviewQuestionPublic(
                    question=q_text,
                    category="project_deep_dive",
                    why_asked=("Probes ownership and real trade-offs in your confirmed project."),
                    key_points=[
                        "Problem constraints & alternatives considered",
                        "Debugging or testing approach",
                        "What you would improve with hindsight",
                    ],
                    fact_ids=[fact.fact_id],
                    origin="question_bank",
                )
            )

    fallback_angles = [
        (
            "problem_solving",
            "Debugging scenario for {job_title}: referencing your work in {ctx}, "
            "walk step by step through isolating an unexpected failure in production or tests.",
            "Evaluates systematic root-cause debugging rather than guessing.",
            [
                "Reproducing the issue cleanly",
                "Inspecting logs/inputs/state",
                "Adding a regression test",
            ],
        ),
        (
            "behavioral",
            "Referencing {ctx}, tell me about a time technical feedback or a shifting "
            "requirement changed how you delivered your work.",
            "Measures adaptability and collaboration backed by real coursework or internships.",
            [
                "Initial assumption vs feedback",
                "Concrete adjustment made",
                "Verification outcome",
            ],
        ),
        (
            "technical",
            "Thinking about security and reliability for {job_title}, what validation or "
            "failure handling would you add around your implementation in {ctx}?",
            "Checks defensive engineering habits relevant to student-to-engineer transitions.",
            [
                "Input validation & auth boundaries",
                "Timeout / fallback behavior",
                "Data privacy awareness",
            ],
        ),
        (
            "problem_solving",
            "If usage on {ctx} grew 10x after launch for {job_title}, what component would "
            "hit limits first and how would you measure it?",
            "Tests practical scalability reasoning without memorizing trivia.",
            [
                "Hotspot identification",
                "Database / I/O bottlenecks",
                "Measurable before/after checks",
            ],
        ),
    ]
    idx = 0
    while len(questions) < 8:
        fact = anchor_facts[idx % len(anchor_facts)]
        angle = fallback_angles[idx % len(fallback_angles)]
        ctx = _short_ctx(fact, job_title)
        q_text = angle[1].format(job_title=job_title, ctx=ctx)
        if q_text.lower() not in seen_questions:
            seen_questions.add(q_text.lower())
            questions.append(
                InterviewQuestionPublic(
                    question=q_text,
                    category=angle[0],
                    why_asked=angle[2],
                    key_points=list(angle[3]),
                    fact_ids=[fact.fact_id],
                    origin="question_bank",
                )
            )
        idx += 1
        if idx > 24:
            break

    return questions[:10]
