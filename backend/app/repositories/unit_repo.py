"""Unit repository for database operations."""

import builtins
from math import ceil
from typing import Any

from attr import dataclass
from sqlalchemy import asc, desc, inspect
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.carbon_report import CarbonReport
from app.models.unit import Unit
from app.schemas.unit import UnitUpdate
from app.utils.sql_like import escape_like


@dataclass
class UpsertResult:
    created: int
    updated: int
    total: int
    data: list[Unit]

    def __str__(self) -> str:
        return (
            f"{self.total} processed ({self.created} created, {self.updated} updated)"
        )


class UnitRepository:
    """Repository for Unit database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, unit_id: int | None) -> Unit | None:
        """Get unit by ID (integer)."""
        if unit_id is None:
            return None
        result = await self.session.exec(select(Unit).where(Unit.id == unit_id))
        return result.one_or_none()

    async def get_by_institutional_id(
        self, institutional_id: str | None
    ) -> Unit | None:
        """Get unit by institutional_id."""
        if institutional_id is None:
            return None
        result = await self.session.exec(
            select(Unit).where(col(Unit.institutional_id) == institutional_id)
        )
        return result.one_or_none()

    async def get_by_id_or_code(self, identifier: int | str | None) -> Unit | None:
        """Get unit by either integer ID or string code."""
        if identifier is None:
            return None
        if isinstance(identifier, int):
            return await self.get_by_id(identifier)
        # Try as institutional_id (string)
        return await self.get_by_institutional_id(identifier)

    async def get_by_ids(self, unit_ids: builtins.list[int]) -> builtins.list[Unit]:
        """Get multiple units by IDs (integers)."""
        result = await self.session.exec(select(Unit).where(col(Unit.id).in_(unit_ids)))
        return list(result.all())

    async def get_by_institutional_ids(
        self, institutional_ids: builtins.list[str]
    ) -> builtins.list[Unit]:
        """Get multiple units by institutional_ids."""
        result = await self.session.exec(
            select(Unit).where(col(Unit.institutional_id).in_(institutional_ids))
        )
        return list(result.all())

    async def list(
        self,
        skip: int = 0,
        limit: int = 100,
        unit_id_filter: builtins.list[int] | None = None,
        institutional_id_filter: builtins.list[str] | None = None,
    ) -> builtins.list[Unit]:
        """List units with optional filters."""
        query = select(Unit)

        if unit_id_filter:
            query = query.where(col(Unit.id).in_(unit_id_filter))
        if institutional_id_filter:
            query = query.where(col(Unit.institutional_id).in_(institutional_id_filter))

        query = query.offset(skip).limit(limit)
        result = await self.session.exec(query)
        return list(result.all())

    # // WIP, maybe deadcode
    async def get_units_with_filters(
        self,
        years: builtins.list[int] | None = None,
        path_name: str | None = None,
        name: str | None = None,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "name",
        descending: bool = False,
    ):

        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)

        # ---- Step 1: Get distinct unit IDs ----
        id_stmt = select(Unit.id)

        if years:
            id_stmt = id_stmt.join(
                CarbonReport,
                col(CarbonReport.unit_id) == col(Unit.id),
            ).where(col(CarbonReport.year).in_(years))

        if path_name:
            id_stmt = id_stmt.where(col(Unit.path_name) == path_name)

        # 🔎 Name filter (case-insensitive)
        if name:
            id_stmt = id_stmt.where(
                col(Unit.name).ilike(f"%{escape_like(name)}%", escape="\\")
            )

        id_stmt = id_stmt.distinct()

        # ---- Count ----
        count_stmt = select(func.count()).select_from(id_stmt.subquery())
        total = (await self.session.exec(count_stmt)).one()

        # ---- Step 2: Fetch full Units using IDs ----
        offset = (page - 1) * page_size

        units_stmt = select(Unit).where(col(Unit.id).in_(id_stmt))

        # Sorting
        ALLOWED_SORT_FIELDS = {
            "name": col(Unit.name),
            "id": col(Unit.id),
        }

        column = ALLOWED_SORT_FIELDS.get(sort_by, col(Unit.name))
        order_clause: Any = desc(column) if descending else asc(column)

        units_stmt = units_stmt.order_by(order_clause).offset(offset).limit(page_size)

        rows = (await self.session.exec(units_stmt)).all()

        total_pages = ceil(total / page_size) if total else 1

        return {
            "data": rows,
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
        }

    async def create(
        self,
        data: Unit,
    ) -> Unit:
        """Create a new unit."""
        db_obj = Unit.model_validate({**data.model_dump()})
        self.session.add(db_obj)
        await self.session.flush()
        await self.session.refresh(db_obj)
        return db_obj

    async def bulk_create(self, units: builtins.list[Unit]) -> builtins.list[Unit]:
        """Bulk create units."""
        # db_objs = [Unit.model_validate(unit) for unit in units]
        self.session.add_all(units)
        await self.session.flush()
        return units

    async def bulk_upsert(self, units: builtins.list[Unit]) -> UpsertResult:
        """Insert-or-update by ``institutional_code`` (the unique key).

        **Race safety (#1236):** ``units`` is a GLOBAL table (not
        year-scoped) so two parallel ``unit_sync`` jobs for different
        years both upsert the same set of Accred units.  The previous
        implementation did SELECT-then-MERGE, which races between two
        transactions: both observe "code X doesn't exist", both INSERT,
        the second hits ``ix_units_institutional_code`` and raises
        ``UniqueViolation``.  The Postgres path now uses
        ``INSERT … ON CONFLICT (institutional_code) DO UPDATE`` —
        race-safe by construction at the database level.  The SQLite
        fallback keeps the legacy SELECT/MERGE because the test
        fixture's single-writer model already serialises (no race
        possible inside one engine).
        """
        if not units:
            return UpsertResult(created=0, updated=0, total=0, data=[])

        try:
            dialect_name = self.session.get_bind().dialect.name
        except Exception:
            dialect_name = ""

        if dialect_name == "postgresql":
            return await self._bulk_upsert_on_conflict(units)
        return await self._bulk_upsert_select_then_merge(units)

    async def _bulk_upsert_on_conflict(
        self, units: builtins.list[Unit]
    ) -> UpsertResult:
        """Postgres ``INSERT … ON CONFLICT DO UPDATE`` path — race-safe."""
        # Count "created" by checking which codes are NEW before the
        # write.  The count is informational (used in
        # ``UpsertResult.__str__``); slightly stale under concurrency
        # but never wrong by more than one parallel writer's batch.
        codes = [u.institutional_code for u in units]
        existing_codes: set[str | None] = {
            code
            for (code,) in (
                await self.session.execute(
                    select(Unit.institutional_code).where(
                        col(Unit.institutional_code).in_(codes)
                    )
                )
            ).all()
        }

        # Build value dicts.  ``id`` is excluded (auto-assigned for new
        # rows; preserved for existing via the conflict-update returning
        # the same row).  SQLModel exposes the mapped SQLAlchemy Table
        # through the metaclass, invisible to static type checkers, so
        # go through ``inspect()`` instead of ``Unit.__table__``.
        table = inspect(Unit).local_table
        value_dicts = [
            {c.name: getattr(unit, c.name) for c in table.columns if c.name != "id"}
            for unit in units
        ]
        insert_stmt = pg_insert(Unit).values(value_dicts)
        # On conflict, update every column except the conflict target and
        # the id (preserve the existing row's id so FKs stay valid).
        update_cols = {
            c: insert_stmt.excluded[c]
            for c in value_dicts[0]
            if c != "institutional_code"
        }
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=["institutional_code"],
            set_=update_cols,
        ).returning(Unit)
        result = await self.session.execute(upsert_stmt)
        merged = list(result.scalars().all())

        created = sum(1 for u in units if u.institutional_code not in existing_codes)
        updated = len(units) - created
        return UpsertResult(
            created=created, updated=updated, total=len(units), data=merged
        )

    async def _bulk_upsert_select_then_merge(
        self, units: builtins.list[Unit]
    ) -> UpsertResult:
        """SQLite fallback — single-writer engine, no race to worry about."""
        rows = (
            await self.session.exec(select(col(Unit.institutional_code), col(Unit.id)))
        ).all()
        existing: dict[str | None, int] = {
            code: uid for code, uid in rows if uid is not None
        }

        created = 0
        updated = 0
        merged = []
        for unit in units:
            existing_id = existing.get(unit.institutional_code)
            unit.id = existing_id
            if existing_id is not None:
                updated += 1
            else:
                created += 1
            result = await self.session.merge(unit)
            merged.append(result)
        return UpsertResult(
            created=created, updated=updated, total=len(units), data=merged
        )

    async def update(self, data: UnitUpdate) -> Unit | None:
        """Update an existing unit."""
        statement = await self.session.exec(select(Unit).where(col(Unit.id) == data.id))
        db_obj = statement.one_or_none()

        if not db_obj:
            return None

        # 2. Update fields from input model (only provided fields)
        update_data = data.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(db_obj, field, value)
        # 4. Save
        self.session.add(db_obj)
        await self.session.flush()
        return db_obj

    async def upsert(
        self,
        unit_data: Unit,
    ) -> Unit:
        """Create or update a unit by code."""
        # Look up by institutional_id for upsert operations
        existing = await self.get_by_institutional_id(unit_data.institutional_id)

        # so provider is wrong
        # And cost_centers are not updated
        if existing and existing.id:
            update_payload = UnitUpdate(
                id=existing.id,
                name=unit_data.name,
                principal_user_institutional_id=unit_data.principal_user_institutional_id,
            )
            updated_value = await self.update(update_payload)
            if updated_value is None:
                raise ValueError("Failed to update existing unit")
            return updated_value
        else:
            if not unit_data.institutional_code:
                raise ValueError("Unit institutional code is required")

            return await self.create(unit_data)

    async def count(self, filters: dict | None = None) -> int:
        """Count units with optional filters."""
        query = select(func.count()).select_from(Unit)

        if filters:
            for key, value in filters.items():
                if hasattr(Unit, key):
                    query = query.where(getattr(Unit, key) == value)

        result = await self.session.execute(query)
        return result.scalar_one()
