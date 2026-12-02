"""Load and idempotently seed backend/data/skills_taxonomy.json into PostgreSQL."""

import json
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.skill_repo import SkillRepository, TaxonomyEntry

DEFAULT_TAXONOMY_PATH = Path(__file__).resolve().parents[2] / "data" / "skills_taxonomy.json"


def load_taxonomy_entries(path: Path = DEFAULT_TAXONOMY_PATH) -> list[TaxonomyEntry]:
    """Read and validate canonical taxonomy entries from disk JSON."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries: list[TaxonomyEntry] = []
    seen_lower: set[str] = set()
    for item in raw:
        canonical = str(item["canonical_name"]).strip()
        category = str(item["category"]).strip()
        aliases = tuple(str(a).strip() for a in item.get("aliases", []) if str(a).strip())
        key = canonical.lower()
        if not canonical or key in seen_lower:
            continue
        seen_lower.add(key)
        entries.append(
            TaxonomyEntry(canonical_name=canonical, category=category, aliases=aliases)
        )
    return entries


async def seed_taxonomy(
    session: AsyncSession, *, path: Path = DEFAULT_TAXONOMY_PATH
) -> int:
    """Upsert all canonical taxonomy entries into the skills table cleanly."""
    entries = load_taxonomy_entries(path)
    repo = SkillRepository(session)
    count = await repo.upsert_taxonomy(entries)
    await session.commit()
    return count
