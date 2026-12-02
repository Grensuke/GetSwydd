"""Database repository for canonical skills taxonomy seeding and lookup."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.profile import Skill


@dataclass(frozen=True)
class TaxonomyEntry:
    """Typed canonical skill taxonomy definition loaded from JSON."""

    canonical_name: str
    category: str
    aliases: tuple[str, ...]


class SkillRepository:
    """Read and idempotently seed canonical skills."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_all(self) -> list[Skill]:
        """Return all canonical skills sorted alphabetically."""
        stmt = select(Skill).order_by(Skill.canonical_name.asc())
        return list((await self.session.execute(stmt)).scalars().all())

    async def upsert_taxonomy(self, entries: Sequence[TaxonomyEntry]) -> int:
        """Idempotently upsert canonical skills and their aliases without duplicates."""
        if not entries:
            return 0
        values = [
            {
                "canonical_name": entry.canonical_name,
                "category": entry.category,
                "aliases": list(entry.aliases),
            }
            for entry in entries
        ]
        stmt = pg_insert(Skill).values(values)
        upsert_stmt = stmt.on_conflict_do_update(
            index_elements=[Skill.canonical_name],
            set_={
                "category": stmt.excluded.category,
                "aliases": stmt.excluded.aliases,
            },
        )
        await self.session.execute(upsert_stmt)
        await self.session.flush()
        return len(values)
