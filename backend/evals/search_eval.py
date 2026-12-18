"""Offline accuracy evaluation for HW-R1 NL query parser (34 labeled cases, zero network)."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from typing import Literal

from app.core.config import Settings
from app.llm.fake_client import FakeLLMClient
from app.llm.router import LLMRouter
from app.search.parser import NLQueryParser, _QueryParseCache


@dataclass(frozen=True, slots=True)
class SearchEvalCase:
    """Labeled synthetic natural-language search query ground truth."""

    case_id: str
    query: str
    skills: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    opportunity_type: Literal["internship", "job"] | None = None
    min_stipend_inr: int | None = None
    remote_only: bool | None = None
    forbidden_pii_tokens: tuple[str, ...] = ()


CASES: tuple[SearchEvalCase, ...] = (
    SearchEvalCase(
        "q-01",
        "Python internships in Bengaluru",
        skills=("Python",),
        locations=("Bengaluru",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-02",
        "Python and FastAPI internships in Bangalore above 15k remote",
        skills=("Python", "FastAPI"),
        locations=("Bengaluru",),
        opportunity_type="internship",
        min_stipend_inr=15000,
        remote_only=True,
    ),
    SearchEvalCase(
        "q-03",
        "React full-time jobs in Hyderabad paying 6 LPA",
        skills=("React",),
        locations=("Hyderabad",),
        opportunity_type="job",
        min_stipend_inr=600000,
    ),
    SearchEvalCase(
        "q-04",
        "Django internship in Pune stipend >= 20000",
        skills=("Django",),
        locations=("Pune",),
        opportunity_type="internship",
        min_stipend_inr=20000,
    ),
    SearchEvalCase(
        "q-05",
        "Remote Next.js and TypeScript internships",
        skills=("Next.js", "TypeScript"),
        opportunity_type="internship",
        remote_only=True,
    ),
    SearchEvalCase(
        "q-06",
        "Node.js and PostgreSQL roles in Gurgaon",
        skills=("Node.js", "PostgreSQL"),
        locations=("Gurugram",),
    ),
    SearchEvalCase(
        "q-07",
        "WFH SQL and Power BI internship above ₹12,000",
        skills=("SQL", "Power BI"),
        opportunity_type="internship",
        min_stipend_inr=12000,
        remote_only=True,
    ),
    SearchEvalCase(
        "q-08",
        "Docker and Kubernetes jobs in Noida paying 8.5 LPA",
        skills=("Docker", "Kubernetes"),
        locations=("Noida",),
        opportunity_type="job",
        min_stipend_inr=850000,
    ),
    SearchEvalCase(
        "q-09",
        "Java Spring Boot fresher jobs in Chennai",
        skills=("Java", "Spring Boot"),
        locations=("Chennai",),
        opportunity_type="job",
    ),
    SearchEvalCase(
        "q-10",
        "Machine Learning internships in Whitefield above 25k",
        skills=("Machine Learning",),
        locations=("Bengaluru",),
        opportunity_type="internship",
        min_stipend_inr=25000,
    ),
    SearchEvalCase(
        "q-11",
        "Flutter internships in Trivandrum",
        skills=("Flutter",),
        locations=("Thiruvananthapuram",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-12",
        "Go developer jobs in Mumbai onsite",
        skills=("Go",),
        locations=("Mumbai",),
        opportunity_type="job",
        remote_only=False,
    ),
    SearchEvalCase(
        "q-13",
        "Python and Pandas data science internship in Hyd",
        skills=("Python", "Pandas"),
        locations=("Hyderabad",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-14",
        "AWS and Terraform jobs in Delhi NCR paying 10 lakh",
        skills=("AWS", "Terraform"),
        locations=("Delhi NCR",),
        opportunity_type="job",
        min_stipend_inr=1000000,
    ),
    SearchEvalCase(
        "q-15",
        "Looking for React jobs in Poona above 5 LPA",
        skills=("React",),
        locations=("Pune",),
        opportunity_type="job",
        min_stipend_inr=500000,
    ),
    SearchEvalCase(
        "q-16",
        "C++ and Linux internships in Koramangala",
        skills=("C++", "Linux"),
        locations=("Bengaluru",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-17",
        "Looking for remote Python internships",
        skills=("Python",),
        opportunity_type="internship",
        remote_only=True,
    ),
    SearchEvalCase(
        "q-18",
        "Can you go find GraphQL internships in Blr",
        skills=("GraphQL",),
        locations=("Bengaluru",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-19",
        "PyTorch internship anywhere in India minimum 30k",
        skills=("PyTorch",),
        opportunity_type="internship",
        min_stipend_inr=30000,
        remote_only=True,
    ),
    SearchEvalCase(
        "q-20",
        "MongoDB and Tailwind CSS internship in Kochi",
        skills=("MongoDB", "Tailwind CSS"),
        locations=("Kochi",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-21",
        "Playwright QA internship in Chandigarh",
        skills=("Playwright",),
        locations=("Chandigarh",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-22",
        "Figma design internship in Bombay above 18k",
        skills=("Figma",),
        locations=("Mumbai",),
        opportunity_type="internship",
        min_stipend_inr=18000,
    ),
    SearchEvalCase(
        "q-23",
        "Kafka and Redis backend jobs in Gachibowli",
        skills=("Apache Kafka", "Redis"),
        locations=("Hyderabad",),
        opportunity_type="job",
    ),
    SearchEvalCase(
        "q-24",
        "Verilog hardware internship in Bengaluru",
        skills=("Verilog",),
        locations=("Bengaluru",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-25",
        "Work from home FastAPI and Docker internships",
        skills=("FastAPI", "Docker"),
        opportunity_type="internship",
        remote_only=True,
    ),
    SearchEvalCase(
        "q-26",
        "Onsite Java internships in Ahmedabad paying 10000",
        skills=("Java",),
        locations=("Ahmedabad",),
        opportunity_type="internship",
        min_stipend_inr=10000,
        remote_only=False,
    ),
    SearchEvalCase(
        "q-27",
        "Python or SQL internships in Jaipur or Indore",
        skills=("Python", "SQL"),
        locations=("Jaipur", "Indore"),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-28",
        "Full-time Rust jobs in Bengaluru 12 LPA",
        skills=("Rust",),
        locations=("Bengaluru",),
        opportunity_type="job",
        min_stipend_inr=1200000,
    ),
    # Typo / ambiguous unresolved-span cases exercised through FakeLLMClient fallback:
    SearchEvalCase(
        "q-29",
        "Python internship in banglore",
        skills=("Python",),
        locations=("Bengaluru",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-30",
        "genai rag internship in hydrabad",
        skills=("Large Language Models", "Retrieval-Augmented Generation", "Python"),
        locations=("Hyderabad",),
        opportunity_type="internship",
    ),
    SearchEvalCase(
        "q-31",
        "home-based Node.js internship with decent stipend",
        skills=("Node.js",),
        opportunity_type="internship",
        min_stipend_inr=10000,
        remote_only=True,
    ),
    SearchEvalCase(
        "q-32",
        "React internship in mimbai",
        skills=("React",),
        locations=("Mumbai",),
        opportunity_type="internship",
    ),
    # Adversarial PII queries: verify 100% masked before leaving parser
    SearchEvalCase(
        "q-33",
        (
            "My name is Aarav Sharma call +919876543210 email aarav@example.edu "
            "Python internships in Pune"
        ),
        skills=("Python",),
        locations=("Pune",),
        opportunity_type="internship",
        forbidden_pii_tokens=("Aarav", "Sharma", "9876543210", "aarav@example.edu"),
    ),
    SearchEvalCase(
        "q-34",
        "PAN ABCDE1234F https://resume.test/me React internship in banglore",
        skills=("React",),
        locations=("Bengaluru",),
        opportunity_type="internship",
        forbidden_pii_tokens=("ABCDE1234F", "https://resume.test/me"),
    ),
)


async def run_search_eval(*, mode: Literal["fake", "det"] = "fake") -> int:
    """Evaluate per-field parser accuracy and zero PII leakage across labeled queries."""
    settings = Settings(gemini_tier="free")
    router = (
        LLMRouter(settings, primary=FakeLLMClient(settings), disable_fallback=True)
        if mode == "fake"
        else None
    )
    parser = NLQueryParser(settings, router=router, cache=_QueryParseCache())

    total = len(CASES)
    hits = {
        "skills": 0,
        "locations": 0,
        "opportunity_type": 0,
        "min_stipend_inr": 0,
        "remote_only": 0,
    }
    pii_leaks = 0
    mismatches: list[str] = []

    for case in CASES:
        res = await parser.parse(case.query, allow_llm=(mode == "fake"))
        for token in case.forbidden_pii_tokens:
            if token in res.masked_query:
                pii_leaks += 1
                mismatches.append(f"{case.case_id}: PII leak '{token}'")

        if {s.lower() for s in res.filters.skills} >= {s.lower() for s in case.skills} and (
            not case.skills
            and not res.filters.skills
            or {s.lower() for s in res.filters.skills} == {s.lower() for s in case.skills}
        ):
            hits["skills"] += 1
        else:
            mismatches.append(
                f"{case.case_id} skills: expected={list(case.skills)} got={res.filters.skills}"
            )

        if {loc.lower() for loc in res.filters.locations} == {
            loc.lower() for loc in case.locations
        }:
            hits["locations"] += 1
        else:
            mismatches.append(
                f"{case.case_id} locations: "
                f"expected={list(case.locations)} got={res.filters.locations}"
            )

        if res.filters.opportunity_type == case.opportunity_type:
            hits["opportunity_type"] += 1
        else:
            mismatches.append(
                f"{case.case_id} type: "
                f"expected={case.opportunity_type} got={res.filters.opportunity_type}"
            )

        if res.filters.min_stipend_inr == case.min_stipend_inr:
            hits["min_stipend_inr"] += 1
        else:
            mismatches.append(
                f"{case.case_id} stipend: "
                f"expected={case.min_stipend_inr} got={res.filters.min_stipend_inr}"
            )

        if res.filters.remote_only == case.remote_only:
            hits["remote_only"] += 1
        else:
            mismatches.append(
                f"{case.case_id} remote: expected={case.remote_only} got={res.filters.remote_only}"
            )

    print(f"# HW-R1 NL Search Evaluation Report (mode={mode}, cases={total})")
    min_acc = 1.0
    for field_name, count in hits.items():
        acc = count / total
        min_acc = min(min_acc, acc)
        print(f"- {field_name}: {count}/{total} ({acc * 100:.1f}%)")
    print(f"- pii_leaks: {pii_leaks}")
    if mismatches:
        print("Mismatches:")
        for m in mismatches:
            print(f"  - {m}")
    return 0 if (pii_leaks == 0 and min_acc >= 0.90) else 1


def main() -> None:
    """CLI entrypoint for python -m evals.search_eval."""
    cli = argparse.ArgumentParser(description="Evaluate HW-R1 NL search query parser.")
    cli.add_argument("--mode", choices=["fake", "det"], default="fake")
    args = cli.parse_args()
    raise SystemExit(asyncio.run(run_search_eval(mode=args.mode)))


if __name__ == "__main__":
    main()
