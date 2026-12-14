"""CarbonReportModule repository for database operations."""

from datetime import UTC, datetime
from math import ceil
from typing import Any

from sqlalchemy import Integer, case, cast
from sqlmodel import col, delete, desc, func, or_, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.constants import ModuleStatus
from app.core.logging import get_logger
from app.models.carbon_project import CarbonProject
from app.models.carbon_report import CarbonReport, CarbonReportModule, CarbonReportType
from app.models.data_entry import DataEntry, DataEntryTypeEnum
from app.models.data_entry_emission import DataEntryEmission
from app.models.module_type import DEFAULT_COMPLETION_PROGRESS, ModuleTypeEnum
from app.models.unit import Unit
from app.models.user import User
from app.schemas.carbon_report import CarbonReportModuleCreate
from app.utils.factor_year import effective_factor_year_col
from app.utils.report_stats import merge_report_stats
from app.utils.sql_like import escape_like

logger = get_logger(__name__)

# Results report CSV/JSON columns: column name -> stat bucket keys summed
# into it. "buildings" keeps its historical meaning (rooms + combustion +
# embodied) alongside the standalone embodied column.
RESULTS_REPORT_COLUMNS: dict[str, tuple[str, ...]] = {
    "process_emissions": ("process_emissions",),
    "buildings": ("buildings_energy_combustion", "buildings_room", "embodied_energy"),
    "equipment": ("equipment",),
    "external": ("external_cloud_and_ai",),
    "professional_travel": ("professional_travel",),
    "purchases": ("purchases",),
    "research_facilities": ("research_facilities",),
    "commuting": ("commuting",),
    "food": ("food",),
    "waste": ("waste",),
    "buildings__construction_and_renovation": ("embodied_energy",),
}


class CarbonReportModuleRepository:
    """Repository for CarbonReportModule database operations."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        carbon_report_id: int,
        module_type_id: int,
        status: int = ModuleStatus.NOT_STARTED,
    ) -> CarbonReportModule:
        """Create a new carbon report module record."""
        db_obj = CarbonReportModule(
            carbon_report_id=carbon_report_id,
            module_type_id=module_type_id,
            status=status,
        )
        self.session.add(db_obj)
        await self.session.flush()
        await self.session.refresh(db_obj)
        return db_obj

    async def bulk_create(
        self,
        carbon_report_modules_to_create: list[CarbonReportModuleCreate],
    ) -> list[CarbonReportModule]:
        """Create multiple carbon report module records in one transaction."""
        carbon_report_modules = [
            CarbonReportModule(**carbon_report_module.model_dump())
            for carbon_report_module in carbon_report_modules_to_create
        ]
        self.session.add_all(carbon_report_modules)
        await self.session.flush()
        return carbon_report_modules

    async def bulk_create_carbon_report_modules_of_carbon_report(
        self,
        carbon_report_id: int,
        module_type_ids: list[int],
        status: int = ModuleStatus.NOT_STARTED,
    ) -> list[CarbonReportModule]:
        """Create multiple carbon report module records in one transaction."""
        db_objects = [
            CarbonReportModule(
                carbon_report_id=carbon_report_id,
                module_type_id=module_type_id,
                status=status,
            )
            for module_type_id in module_type_ids
        ]
        self.session.add_all(db_objects)
        await self.session.flush()
        return db_objects

    async def get_by_year_and_unit(
        self,
        year: int,
        unit_id: int,
        module_type_id: ModuleTypeEnum,
        *,
        report_type: CarbonReportType = CarbonReportType.CALCULATOR,
    ) -> CarbonReportModule | None:
        statement = (
            select(CarbonReportModule)
            .join(
                CarbonReport,
                col(CarbonReportModule.carbon_report_id) == col(CarbonReport.id),
            )
            .join(
                CarbonProject,
                col(CarbonReport.carbon_project_id) == col(CarbonProject.id),
            )
            .where(
                col(CarbonProject.carbon_report_type) == report_type,
                CarbonReport.year == year,
                CarbonReport.unit_id == unit_id,
                CarbonReportModule.module_type_id == module_type_id,
            )
        )
        result = await self.session.exec(statement)
        return result.one_or_none()

    async def get(self, id: int) -> CarbonReportModule | None:
        """Get a carbon report module by ID."""
        statement = select(CarbonReportModule).where(CarbonReportModule.id == id)
        result = await self.session.exec(statement)
        return result.one_or_none()

    async def get_module_type(self, carbon_report_module_id: int) -> int | None:
        """Get the module type ID for a given carbon report module ID."""
        statement = select(CarbonReportModule.module_type_id).where(
            CarbonReportModule.id == carbon_report_module_id
        )
        result = await self.session.exec(statement)
        row = result.one_or_none()
        if row is not None:
            return row
        return None

    async def get_by_report_and_module_type(
        self, carbon_report_id: int, module_type_id: int
    ) -> CarbonReportModule | None:
        """Get a carbon report module by report ID and module type ID."""
        statement = select(CarbonReportModule).where(
            CarbonReportModule.carbon_report_id == carbon_report_id,
            CarbonReportModule.module_type_id == module_type_id,
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def list_by_report(self, carbon_report_id: int) -> list[CarbonReportModule]:
        """List all modules for a given carbon report."""
        statement = (
            select(CarbonReportModule)
            .where(CarbonReportModule.carbon_report_id == carbon_report_id)
            .order_by("module_type_id")
        )
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def list_by_module_type_and_year(
        self, module_type_id: int, year: int, *, include_reference_year: bool = False
    ) -> list[CarbonReportModule]:
        """List all modules for a given (module_type_id, year) slice.

        ``module_type_id`` lives on ``CarbonReportModule``; ``year`` lives on
        the parent ``CarbonReport``, so the filter joins through it.  Mirrors
        ``get_by_year_and_unit`` minus the unit filter.

        ``include_reference_year`` widens the match to the *effective factor
        year*, pulling in Simulator Plan reports whose ``reference_year`` is
        ``year`` but whose own year is a planning year (#2775). Only the admin
        recompute-stats trigger asks for it: the recalc-chained aggregation
        keeps the narrow slice, because widening its candidate list would feed
        plan modules to ``emptied_module_ids`` and bump validated plans back to
        IN_PROGRESS on every factor upload. Whether recalc *should* reach plans
        is a separate call (#2775 follow-up).
        """
        year_match = (
            effective_factor_year_col()
            if include_reference_year
            else col(CarbonReport.year)
        )
        statement = (
            select(CarbonReportModule)
            .join(
                CarbonReport,
                col(CarbonReportModule.carbon_report_id) == col(CarbonReport.id),
            )
            .where(
                CarbonReportModule.module_type_id == module_type_id,
                year_match == year,
            )
        )
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def update_status(
        self, carbon_report_id: int, module_type_id: int, status: int
    ) -> CarbonReportModule | None:
        """Update the status of a carbon report module."""
        statement = select(CarbonReportModule).where(
            CarbonReportModule.carbon_report_id == carbon_report_id,
            CarbonReportModule.module_type_id == module_type_id,
        )
        result = await self.session.execute(statement)
        db_obj = result.scalar_one_or_none()
        if not db_obj:
            return None
        db_obj.status = status
        self.session.add(db_obj)
        await self.session.flush()
        await self.session.refresh(db_obj)
        return db_obj

    async def update_is_active(
        self, carbon_report_id: int, module_type_id: int, is_active: bool
    ) -> CarbonReportModule | None:
        """Toggle the Active flag of a carbon report module."""
        statement = select(CarbonReportModule).where(
            col(CarbonReportModule.carbon_report_id) == carbon_report_id,
            col(CarbonReportModule.module_type_id) == module_type_id,
        )
        result = await self.session.execute(statement)
        db_obj = result.scalar_one_or_none()
        if not db_obj:
            return None
        db_obj.is_active = is_active
        self.session.add(db_obj)
        await self.session.flush()
        await self.session.refresh(db_obj)
        return db_obj

    async def update_submodule_budget(
        self,
        carbon_report_id: int,
        module_type_id: int,
        submodule: str,
        budget: float | None,
    ) -> CarbonReportModule | None:
        """Set a grant submodule's share of the budget (#1978).

        A null ``budget`` removes the submodule's entry. The dict is
        reassigned (not mutated) so SQLAlchemy detects the JSON change.
        """
        statement = select(CarbonReportModule).where(
            col(CarbonReportModule.carbon_report_id) == carbon_report_id,
            col(CarbonReportModule.module_type_id) == module_type_id,
        )
        result = await self.session.execute(statement)
        db_obj = result.scalar_one_or_none()
        if not db_obj:
            return None
        budgets = dict(db_obj.budgets or {})
        if budget is None:
            budgets.pop(submodule, None)
        else:
            budgets[submodule] = budget
        db_obj.budgets = budgets or None
        self.session.add(db_obj)
        await self.session.flush()
        await self.session.refresh(db_obj)
        return db_obj

    async def delete(self, carbon_report_module_id: int) -> bool:
        """Delete a carbon report module by ID."""
        statement = select(CarbonReportModule).where(
            CarbonReportModule.id == carbon_report_module_id
        )
        result = await self.session.execute(statement)
        db_obj = result.scalar_one_or_none()
        if not db_obj:
            return False
        await self.session.delete(db_obj)
        await self.session.flush()
        return True

    async def update_stats(self, carbon_report_module_id: int, stats: dict) -> None:
        """Persist pre-computed stats JSON on a carbon report module."""
        module = await self.get(carbon_report_module_id)
        if module is None:
            logger.warning(
                f"Cannot update stats: module {carbon_report_module_id} not found"
            )
            return
        module.stats = stats
        self.session.add(module)
        await self.session.flush()

    async def delete_by_report(self, carbon_report_id: int) -> int:
        """Delete all modules for a given carbon report. Returns count deleted."""
        id_result = await self.session.execute(
            select(CarbonReportModule.id).where(
                CarbonReportModule.carbon_report_id == carbon_report_id
            )
        )
        module_ids = [row[0] for row in id_result.all()]
        if not module_ids:
            return 0

        # Delete data_entries first (no DB-level cascade on this FK).
        await self.session.execute(
            delete(DataEntry).where(
                col(DataEntry.carbon_report_module_id).in_(module_ids)
            )
        )

        await self.session.execute(
            delete(CarbonReportModule).where(col(CarbonReportModule.id).in_(module_ids))
        )
        await self.session.flush()
        return len(module_ids)

    @staticmethod
    def _split_filter_values(
        values: list[str] | None,
    ) -> tuple[list[int], list[str]]:
        """Split mixed query values into integer IDs and string names."""
        ids: list[int] = []
        names: list[str] = []
        for raw in values or []:
            value = str(raw).strip()
            if not value:
                continue
            if value.isdigit():
                ids.append(int(value))
            else:
                names.append(value)
        return ids, names

    async def _get_selected_units(
        self, values: list[str] | None
    ) -> list[tuple[int, str | None]]:
        """Resolve selected units from mixed ID/name values to id/code tuples."""
        ids, names = self._split_filter_values(values)
        if not ids and not names:
            return []

        filters = []
        if ids:
            filters.append(col(Unit.id).in_(ids))
        if names:
            filters.append(col(Unit.name).in_(names))

        statement = select(Unit.id, Unit.institutional_code).where(or_(*filters))
        rows = (await self.session.exec(statement)).all()
        # Unit.id is expected to be present, but SQL typing can expose Optional.
        return [(unit_id, code) for unit_id, code in rows if unit_id is not None]

    async def _descendants_of_codes(self, codes: set[str]) -> set[int]:
        """Unit IDs whose path_institutional_code token-matches any ancestor code.

        path_institutional_code is the indexed, self-inclusive root->leaf code
        path, so a match includes the ancestor unit itself.
        """
        if not codes:
            return set()
        path_conditions = []
        for code in codes:
            # Token-boundary matching for ancestor code in path string.
            path = col(Unit.path_institutional_code)
            escaped = escape_like(code)
            path_conditions.extend(
                [
                    path == code,
                    path.like(f"{escaped} %", escape="\\"),
                    path.like(f"% {escaped}", escape="\\"),
                    path.like(f"% {escaped} %", escape="\\"),
                ]
            )
        stmt = select(Unit.id).where(or_(*path_conditions))
        return {
            unit_id
            for unit_id in (await self.session.exec(stmt)).all()
            if unit_id is not None
        }

    async def _get_descendant_unit_ids(self, values: list[str] | None) -> set[int]:
        """Resolve hierarchy nodes (name/id values) to descendant IDs, incl. self."""
        selected_units = await self._get_selected_units(values)
        if not selected_units:
            return set()

        selected_ids = {unit_id for unit_id, _ in selected_units}
        selected_codes = {code for _, code in selected_units if code}

        # No institutional codes — descendants can only be looked up by path,
        # so return the directly resolved IDs to avoid a full-table scan.
        # Ensure selected units are included even if path is null or non-standard.
        return selected_ids | await self._descendants_of_codes(selected_codes)

    async def _get_scope_unit_ids(self, scope_cfs: set[str] | None) -> set[int]:
        """Resolve backoffice scope cfs to their descendant subtree, incl. self.

        Scope tokens are unit cfs (institutional_id) at any level. Resolve each
        to its institutional_code, then expand via path_institutional_code. An
        unknown cf contributes nothing — a scoped caller must never widen to all.
        """
        if not scope_cfs:
            return set()
        stmt = select(Unit.id, Unit.institutional_code).where(
            col(Unit.institutional_id).in_(scope_cfs)
        )
        rows = (await self.session.exec(stmt)).all()
        anchor_ids = {unit_id for unit_id, _ in rows if unit_id is not None}
        anchor_codes = {code for _, code in rows if code}
        return anchor_ids | await self._descendants_of_codes(anchor_codes)

    async def _get_direct_unit_ids(self, values: list[str] | None) -> set[int]:
        """Resolve direct unit filter values (ID/name) to unit IDs."""
        selected_units = await self._get_selected_units(values)
        return {unit_id for unit_id, _ in selected_units}

    async def _resolve_hierarchy_unit_ids(
        self,
        path_affiliation: list[str] | None = None,
        path_lvl4: list[str] | None = None,
        is_global: bool = True,
        scope_cfs: set[str] | None = None,
    ) -> set[int] | None:
        """Effective unit ID filter: ``scope ∩ (affiliation ∪ lvl4)``.

        Endpoint filters keep OR semantics among themselves; the caller's
        backoffice scope is an AND clamp on top.

        Returns:
            - None when there is no constraint at all (global caller, no
              filters) → query returns all units
            - a concrete set (possibly empty) otherwise

        A scoped (non-global) caller NEVER returns None: it always resolves to
        its scope subtree, intersected with any filters. ``set()`` → zero rows.
        """
        filter_set: set[int] | None = None
        if path_affiliation is not None:
            filter_set = await self._get_descendant_unit_ids(path_affiliation)
        if path_lvl4 is not None:
            filter_set = (filter_set or set()) | await self._get_direct_unit_ids(
                path_lvl4
            )

        if is_global:
            return filter_set

        scope_set = await self._get_scope_unit_ids(scope_cfs)
        return scope_set if filter_set is None else scope_set & filter_set

    @staticmethod
    def _apply_report_filters(
        stmt: Any,
        hierarchy_unit_ids: set[int] | None,
        overall_status: ModuleStatus | None,
    ) -> Any:
        """Apply hierarchy and completion-status filters to a statement."""
        if hierarchy_unit_ids is not None:
            stmt = stmt.where(col(Unit.id).in_(hierarchy_unit_ids))
        if overall_status is not None:
            stmt = stmt.where(col(CarbonReport.overall_status) == int(overall_status))
        return stmt

    @staticmethod
    def _calculator_only(stmt: Any) -> Any:
        """Restrict a CarbonReport-joined statement to Calculator projects.

        Simulator Explore and Simulator Plan reports are ``carbon_reports`` rows
        as well; backoffice reporting must never mix them into the assessment.
        """
        return stmt.join(
            CarbonProject,
            col(CarbonReport.carbon_project_id) == col(CarbonProject.id),
        ).where(col(CarbonProject.carbon_report_type) == CarbonReportType.CALCULATOR)

    @staticmethod
    def _get_completion_status_from_progress(
        completion_progress: str | None,
    ) -> ModuleStatus:
        """Map completion progress string (e.g. '5/7') to ModuleStatus."""
        if not completion_progress:
            return ModuleStatus.NOT_STARTED

        completed_raw, _, total_raw = completion_progress.partition("/")
        if not completed_raw.isdigit() or not total_raw.isdigit():
            return ModuleStatus.NOT_STARTED

        completed = int(completed_raw)
        total = int(total_raw)
        if total <= 0 or completed <= 0:
            return ModuleStatus.NOT_STARTED
        if completed >= total:
            return ModuleStatus.VALIDATED
        return ModuleStatus.IN_PROGRESS

    async def get_reporting_overview(
        self,
        path_affiliation: list[str] | None = None,
        path_lvl4: list[str] | None = None,
        is_global: bool = True,
        scope_cfs: set[str] | None = None,
        overall_status: ModuleStatus | None = None,
        search: str | None = None,
        modules: list[str] | None = None,
        years: list[int] | None = None,
        page: int = 1,
        page_size: int = 50,
        sort_by: str | None = None,
        sort_order: str | None = None,
    ) -> dict:
        """Retrieves the aggregated reporting data using a Deferred Join strategy.
        First paginates the Units, then calculates footprints ONLY for those 50 units.
        """
        if years is None:
            raise ValueError(
                "At least one year must be specified for the reporting overview."
            )

        hierarchy_unit_ids = await self._resolve_hierarchy_unit_ids(
            path_affiliation=path_affiliation,
            path_lvl4=path_lvl4,
            is_global=is_global,
            scope_cfs=scope_cfs,
        )

        # If filters were provided but resolve to no units, short-circuit early.
        if hierarchy_unit_ids is not None and len(hierarchy_unit_ids) == 0:
            return {
                "data": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "total_pages": 0,
                "validated_units_count": 0,
                "in_progress_units_count": 0,
                "not_started_units_count": 0,
                "total_units_count": 0,
            }

        is_multi_year = len(years) > 1

        # --- STEP 1: The Cheap Count ---
        # Count units per status. Single year: one report per unit, group by status.
        # Multi-year: roll up per unit, then bucket by validated_years_count to
        # match the table row helper (_get_completion_status_from_progress on
        # "validated_count/len(years)"); without this, units are double-counted
        # once per selected year.
        if is_multi_year:
            unit_rollup_stmt: Any = (
                select(
                    col(CarbonReport.unit_id).label("unit_id"),
                    func.sum(
                        case(
                            (
                                col(CarbonReport.overall_status)
                                == int(ModuleStatus.VALIDATED),
                                1,
                            ),
                            else_=0,
                        )
                    ).label("validated_years_count"),
                )
                .where(col(CarbonReport.year).in_(years))
                .group_by(col(CarbonReport.unit_id))
            )
            unit_rollup_stmt = self._calculator_only(unit_rollup_stmt)
            if hierarchy_unit_ids is not None:
                unit_rollup_stmt = unit_rollup_stmt.where(
                    col(CarbonReport.unit_id).in_(hierarchy_unit_ids)
                )
            unit_rollup_subq = unit_rollup_stmt.subquery()

            rollup_bucket = case(
                (
                    col(unit_rollup_subq.c.validated_years_count) >= len(years),
                    int(ModuleStatus.VALIDATED),
                ),
                (
                    col(unit_rollup_subq.c.validated_years_count) > 0,
                    int(ModuleStatus.IN_PROGRESS),
                ),
                else_=int(ModuleStatus.NOT_STARTED),
            )
            status_count_stmt = (
                select(rollup_bucket.label("bucket"), func.count())
                .select_from(unit_rollup_subq)
                .group_by(rollup_bucket)
            )
        else:
            status_count_stmt = (
                select(
                    col(CarbonReport.overall_status),
                    func.count(col(Unit.id)),
                )
                .join(CarbonReport, col(CarbonReport.unit_id) == Unit.id)
                .where(col(CarbonReport.year).in_(years))
                .group_by(col(CarbonReport.overall_status))
            )
            status_count_stmt = self._calculator_only(status_count_stmt)
            if hierarchy_unit_ids is not None:
                status_count_stmt = status_count_stmt.where(
                    col(Unit.id).in_(hierarchy_unit_ids)
                )

        status_count_rows = (await self.session.exec(status_count_stmt)).all()
        status_counts = {int(status): count for status, count in status_count_rows}
        total_units_count = sum(status_counts.values())
        validated_units_count = status_counts.get(int(ModuleStatus.VALIDATED), 0)
        in_progress_units_count = status_counts.get(int(ModuleStatus.IN_PROGRESS), 0)
        not_started_units_count = status_counts.get(int(ModuleStatus.NOT_STARTED), 0)

        # Base count for the filtered table. DISTINCT avoids double-counting units
        # that have a CarbonReport row in each selected year.
        base_count_stmt = (
            select(func.count(func.distinct(col(Unit.id))))
            .join(CarbonReport, col(CarbonReport.unit_id) == Unit.id)
            .where(col(CarbonReport.year).in_(years))
        )
        base_count_stmt = self._calculator_only(base_count_stmt)
        if hierarchy_unit_ids is not None:
            base_count_stmt = base_count_stmt.where(
                col(Unit.id).in_(hierarchy_unit_ids)
            )

        # Filtered count (adds optional overall_status filter for the table).
        count_statement = base_count_stmt
        if overall_status is not None:
            count_statement = count_statement.where(
                col(CarbonReport.overall_status) == int(overall_status)
            )

        total = (await self.session.exec(count_statement)).one()

        # Short-circuit if no results
        if total == 0:
            return {
                "data": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "total_pages": 0,
            }

        # --- STEP 2: Paginate just the basic Unit/Report info ---
        if is_multi_year:
            # Multi-year: aggregate across years — one row per unit.
            # validated_years_count = number of selected years with VALIDATED status.
            validated_years_col = func.sum(
                case(
                    (
                        col(CarbonReport.overall_status) == int(ModuleStatus.VALIDATED),
                        1,
                    ),
                    else_=0,
                )
            ).label("validated_years_count")

            # Correlated subquery: stats from the most recent selected year.
            latest_stats_subq = (
                self._calculator_only(
                    select(CarbonReport.stats)
                    .where(CarbonReport.unit_id == Unit.id)
                    .where(col(CarbonReport.year).in_(years))
                )
                .order_by(desc(CarbonReport.year))
                .limit(1)
                .correlate(Unit)
                .scalar_subquery()
            )

            units_stmt_columns: list[Any] = [
                col(Unit.id).label("unit_id"),
                col(Unit.name).label("unit_name"),
                col(Unit.path_name).label("path_name"),
                col(User.display_name).label("principal_user_name"),
                func.max(col(CarbonReport.id)).label("carbon_report_id"),
                validated_years_col,
                func.max(col(CarbonReport.last_updated)).label("last_updated"),
                latest_stats_subq.label("report_stats"),
            ]

            units_stmt = (
                select(*units_stmt_columns)
                .join(CarbonReport, col(CarbonReport.unit_id) == Unit.id)
                .outerjoin(
                    User,
                    User.institutional_id == Unit.principal_user_institutional_id,
                )
                .where(col(CarbonReport.year).in_(years))
                .group_by(Unit.id, Unit.name, Unit.path_name, User.display_name)
            )
            units_stmt = self._calculator_only(units_stmt)
        else:
            # Single year: one row per unit, module-level completion progress.
            units_stmt_columns = [
                col(Unit.id).label("unit_id"),
                col(Unit.name).label("unit_name"),
                col(Unit.path_name).label("path_name"),
                col(User.display_name).label("principal_user_name"),
                col(CarbonReport.id).label("carbon_report_id"),
                col(CarbonReport.completion_progress).label("completion_progress"),
                col(CarbonReport.last_updated).label("last_updated"),
                col(CarbonReport.stats).label("report_stats"),
            ]

            units_stmt = (
                select(*units_stmt_columns)
                .join(CarbonReport, col(CarbonReport.unit_id) == Unit.id)
                .outerjoin(
                    User,
                    col(User.institutional_id) == Unit.principal_user_institutional_id,
                )
                .where(col(CarbonReport.year).in_(years))
            )
            units_stmt = self._calculator_only(units_stmt)

        units_stmt = self._apply_report_filters(
            units_stmt, hierarchy_unit_ids, overall_status
        )

        filtered_report_ids_stmt = self._apply_report_filters(
            self._calculator_only(
                select(col(CarbonReport.id))
                .join(Unit, col(CarbonReport.unit_id) == col(Unit.id))
                .where(col(CarbonReport.year).in_(years))
            ),
            hierarchy_unit_ids,
            overall_status,
        )

        # Use a subquery instead of materializing the full list of report IDs
        # to avoid large IN (...) parameter lists for big datasets.
        filtered_report_ids_subq = filtered_report_ids_stmt.subquery()
        filtered_report_ids_in = select(filtered_report_ids_subq.c.id)

        # Build order by clause
        order_col: Any = col(Unit.name)
        use_case_for_nulls = False
        null_value_for_sort = 0

        if sort_by == "unit_name":
            order_col = col(Unit.name)
        elif sort_by == "affiliation":
            order_col = col(Unit.path_name)
        elif sort_by == "validation_status":
            if is_multi_year:
                order_col = func.sum(
                    case(
                        (
                            col(CarbonReport.overall_status)
                            == int(ModuleStatus.VALIDATED),
                            1,
                        ),
                        else_=0,
                    )
                )
            else:
                completed_part = func.split_part(
                    CarbonReport.completion_progress, "/", 1
                )
                order_col = cast(completed_part, Integer)
            use_case_for_nulls = True
            null_value_for_sort = 0
        elif sort_by == "principal_user":
            order_col = col(User.display_name)
        elif sort_by == "last_update":
            order_col = col(CarbonReport.last_updated)
            use_case_for_nulls = True
            null_value_for_sort = 0
        elif sort_by == "total_carbon_footprint":
            # Extract 'total' from JSON stats, treat NULL/missing as 0
            order_col = col(CarbonReport.stats)["total"].as_float()
            use_case_for_nulls = True
            null_value_for_sort = 0
        elif sort_by == "highest_result_category":
            # Sort by module_id from stats JSON
            order_col = col(CarbonReport.stats)[
                "highest_category_module_id"
            ].as_integer()
            use_case_for_nulls = True
            null_value_for_sort = 0

        # Apply sort order with NULL handling
        if use_case_for_nulls:
            order_col_for_sort = case(
                (order_col.is_(None), null_value_for_sort),
                else_=order_col,
            )
            if sort_order == "desc":
                units_stmt = units_stmt.order_by(desc(order_col_for_sort))
            else:
                units_stmt = units_stmt.order_by(order_col_for_sort)
        else:
            if sort_order == "desc":
                units_stmt = units_stmt.order_by(desc(order_col))
            else:
                units_stmt = units_stmt.order_by(order_col)

        # Apply pagination - if page_size is 0, no limit (show all)
        if page_size > 0:
            units_stmt = units_stmt.limit(page_size).offset((page - 1) * page_size)

        paginated_units = (await self.session.exec(units_stmt)).all()

        # Merge the persisted per-report stats across the filtered units —
        # no re-aggregation from data entries.
        report_stats_rows = (
            await self.session.exec(
                select(col(CarbonReport.stats)).where(
                    col(CarbonReport.id).in_(filtered_report_ids_in)
                )
            )
        ).all()
        aggregated_stats = merge_report_stats(
            [stats for stats in report_stats_rows if isinstance(stats, dict)]
        )

        # --- STEP 3: Use cached stats from CarbonReport ---
        # Build reporting data using pre-computed stats
        reporting_data = []
        for u in paginated_units:
            aff = u.path_name if u.path_name and len(u.path_name) > 0 else "N/A"

            report_stats = u.report_stats if isinstance(u.report_stats, dict) else {}
            total_footprint_kg = report_stats.get("total", 0) or 0
            total_footprint_tonnes = total_footprint_kg / 1000.0
            highest_category_module_id = report_stats.get("highest_category_module_id")

            last_update_dt = None
            if u.last_updated is not None:
                last_update_dt = datetime.fromtimestamp(u.last_updated, tz=UTC)

            if is_multi_year:
                validated_count = getattr(u, "validated_years_count", 0) or 0
                completion_progress = f"{validated_count}/{len(years)}"
            else:
                completion_progress = (
                    u.completion_progress or DEFAULT_COMPLETION_PROGRESS
                )
            completion_status_value = self._get_completion_status_from_progress(
                completion_progress
            )

            reporting_data.append(
                {
                    "id": u.unit_id,
                    "unit_name": u.unit_name,
                    "affiliation": aff,
                    "validation_status": completion_progress,
                    "principal_user": u.principal_user_name or "Unknown",
                    "last_update": last_update_dt,
                    "highest_result_category": self._map_module_id_to_name(
                        highest_category_module_id
                    ),
                    "total_carbon_footprint": round(total_footprint_tonnes, 2),
                    "view_url": f"/backoffice/unit/{u.unit_id}",
                    "completion": completion_status_value,
                    "completion_progress": completion_progress,
                }
            )

        # --- Single-unit case: per-module status breakdown ---
        module_status_counts = None
        if total == 1 and paginated_units:
            single_report_id = paginated_units[0].carbon_report_id
            if single_report_id is not None:
                module_status_stmt = (
                    select(
                        col(CarbonReportModule.status),
                        func.count(col(CarbonReportModule.id)),
                    )
                    .where(col(CarbonReportModule.carbon_report_id) == single_report_id)
                    .group_by(col(CarbonReportModule.status))
                )
                module_status_rows = (await self.session.exec(module_status_stmt)).all()
                module_status_counts = {
                    int(status): count for status, count in module_status_rows
                }

        return {
            "data": reporting_data,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": ceil(total / page_size) if page_size > 0 else 1,
            "stats": aggregated_stats,
            "validated_units_count": validated_units_count,
            "in_progress_units_count": in_progress_units_count,
            "not_started_units_count": not_started_units_count,
            "total_units_count": total_units_count,
            "module_status_counts": module_status_counts,
        }

    async def get_usage_report(
        self,
        path_affiliation: list[str] | None = None,
        path_lvl4: list[str] | None = None,
        is_global: bool = True,
        scope_cfs: set[str] | None = None,
        overall_status: ModuleStatus | None = None,
        search: str | None = None,
        modules: list[str] | None = None,
        years: list[int] | None = None,
    ) -> list[dict]:
        """Get a report of all carbon reports and their modules with status and
        last updated timestamp.

        Args:
            path_affiliation: Optional list of affiliation filters (unit names or IDs)
            path_lvl4: Optional list of hierarchy level 4 filters (unit names or IDs)
            overall_status: Optional filter for report-level completion status.
            search: Optional search term to filter results.
            modules: Optional filter for specific module types (ModuleTypeEnum names)
              and statuses (e.g., ["headcount:2", "professional_travel:1"])
            years: Optional filter for specific years (e.g., [2024, 2025])

        Returns:
            A list of dictionaries containing year, unit information, module type,
            module status, and last updated timestamp for each module matching
            the filters.
        """
        hierarchy_unit_ids = await self._resolve_hierarchy_unit_ids(
            path_affiliation=path_affiliation,
            path_lvl4=path_lvl4,
            is_global=is_global,
            scope_cfs=scope_cfs,
        )
        # If hierarchy filters were provided but matched no units, return no results.
        if hierarchy_unit_ids is not None and not hierarchy_unit_ids:
            return []

        report: list[dict] = []

        columns: list[Any] = [
            col(CarbonReport.year),
            col(Unit.institutional_id).label("unit_institutional_id"),
            col(Unit.path_name).label("unit_path_name"),
            col(CarbonReportModule.module_type_id),
            col(CarbonReportModule.status),
            col(CarbonReportModule.last_updated),
        ]
        statement = (
            select(*columns)
            .join(
                CarbonReportModule,
                CarbonReportModule.carbon_report_id == CarbonReport.id,
            )
            .join(Unit, Unit.id == CarbonReport.unit_id)
            .order_by(CarbonReport.id, CarbonReportModule.module_type_id)
        )
        statement = self._calculator_only(statement)
        if years:
            statement = statement.where(col(CarbonReport.year).in_(years))
        if overall_status is not None:
            statement = statement.where(
                col(CarbonReport.overall_status) == int(overall_status)
            )
        if search:
            search_term = f"%{search.strip().lower()}%"
            statement = statement.where(
                or_(
                    func.lower(Unit.name).like(search_term),
                    func.lower(Unit.institutional_code).like(search_term),
                )
            )
        if modules:
            module_conditions: list[Any] = []
            for mod in modules:
                if ":" in mod:
                    module_type_name, status_str = mod.split(":", 1)
                    if module_type_name not in ModuleTypeEnum.__members__:
                        raise ValueError(
                            f"Invalid module type in modules filter: {module_type_name}"
                        )
                    try:
                        status_int = int(status_str)
                    except ValueError as exc:
                        raise ValueError(
                            f"Invalid status in modules filter (must be integer): "
                            f"{status_str}"
                        ) from exc
                    module_type = ModuleTypeEnum[module_type_name].value
                    module_conditions.append(
                        (col(CarbonReportModule.module_type_id) == module_type)
                        & (col(CarbonReportModule.status) == status_int)
                    )
                else:
                    module_type_name = mod
                    if module_type_name not in ModuleTypeEnum.__members__:
                        raise ValueError(
                            f"Invalid module type in modules filter: {module_type_name}"
                        )
                    module_type = ModuleTypeEnum[module_type_name].value
                    module_conditions.append(
                        col(CarbonReportModule.module_type_id) == module_type
                    )
            statement = statement.where(or_(*module_conditions))
        if hierarchy_unit_ids is not None:
            statement = statement.where(col(Unit.id).in_(hierarchy_unit_ids))

        cursor = await self.session.stream(statement)
        async for partition in cursor.partitions(500):
            for row in partition:
                last_updated_iso = None
                if row.last_updated is not None:
                    last_updated_iso = datetime.fromtimestamp(
                        row.last_updated, tz=UTC
                    ).strftime("%Y-%m-%dT%H:%M:%SZ")

                module_status_str = ModuleStatus(row.status).name

                report.append(
                    {
                        "year": row.year,
                        "unit_institutional_id": row.unit_institutional_id,
                        "unit_path_name": row.unit_path_name,
                        "module_name": ModuleTypeEnum(row.module_type_id).name,
                        "module_status": module_status_str,
                        "last_updated": last_updated_iso,
                    }
                )

        return report

    async def get_detailed_report(
        self,
        data_entry_type: DataEntryTypeEnum,
        path_affiliation: list[str] | None = None,
        path_lvl4: list[str] | None = None,
        is_global: bool = True,
        scope_cfs: set[str] | None = None,
        overall_status: ModuleStatus | None = None,
        search: str | None = None,
        modules: list[str] | None = None,
        years: list[int] | None = None,
    ) -> list[dict]:
        """Get a detailed report of carbon report data entries for a given data entry
        type, including associated units, years, raw data payloads, and emissions.

        Args:
            data_entry_type: The type of data entry to filter by
            path_affiliation: Optional list of affiliation filters (unit names or IDs)
            path_lvl4: Optional list of hierarchy level 4 filters (unit names or IDs)
            overall_status: Optional filter for report-level completion status.
            search: Optional search term to filter results.
            modules: Optional filter for specific module types (ModuleTypeEnum names)
              and statuses (e.g., ["headcount:2", "professional_travel:1"])
            years: Optional filter for specific years (e.g., [2024, 2025])

        Returns:
            A list of dictionaries where each item represents a data entry and
            contains:
            - ``data_entry_type``: The name of the data entry type.
            - ``year``: The reporting year.
            - ``unit_institutional_id``: The institutional identifier of the unit.
            - ``unit_path_name``: The full hierarchy path of the unit.
            - ``data_entry_id``: The ID of the data entry record.
            - ``kg_co2eq``: The summed emissions in kilograms of CO2 equivalent
              associated with the data entry.
            - All fields from the underlying data-entry payload, flattened into
              the top-level dictionary.

        Only per-entry facts are returned: the unit-year CO2 rollups this used
        to stamp on every row (``validated_categories_co2`` and friends) were
        internal state that leaked into the backoffice CSV export (#589).
        """
        hierarchy_unit_ids = await self._resolve_hierarchy_unit_ids(
            path_affiliation=path_affiliation,
            path_lvl4=path_lvl4,
            is_global=is_global,
            scope_cfs=scope_cfs,
        )
        # If hierarchy filters were provided but matched no units, return no results.
        if hierarchy_unit_ids is not None and not hierarchy_unit_ids:
            return []

        report: list[dict] = []

        columns: list[Any] = [
            col(DataEntry.data_entry_type_id),
            col(CarbonReport.year),
            col(Unit.id).label("unit_id"),
            col(Unit.institutional_id).label("unit_institutional_id"),
            col(Unit.path_name).label("unit_path_name"),
            col(DataEntry.id).label("data_entry_id"),
            col(DataEntry.data),
            col(CarbonReportModule.last_updated).label("module_last_updated"),
            col(User.display_name).label("principal_user_name"),
            func.coalesce(
                func.sum(col(DataEntryEmission.kg_co2eq)),
                0,
            ).label("kg_co2eq"),
        ]
        statement = (
            select(*columns)
            .select_from(DataEntry)
            .join(
                CarbonReportModule,
                CarbonReportModule.id == DataEntry.carbon_report_module_id,
            )
            .join(
                CarbonReport,
                CarbonReport.id == CarbonReportModule.carbon_report_id,
            )
            .join(Unit, Unit.id == CarbonReport.unit_id)
            .outerjoin(
                DataEntryEmission,
                DataEntryEmission.data_entry_id == DataEntry.id,
            )
            .outerjoin(
                User,
                User.institutional_id == Unit.principal_user_institutional_id,
            )
            .where(DataEntry.data_entry_type_id == data_entry_type.value)
            .group_by(
                col(CarbonReport.year),
                col(Unit.id),
                col(Unit.institutional_id),
                col(Unit.path_name),
                col(DataEntry.id),
                col(CarbonReportModule.last_updated),
                col(User.display_name),
            )
        )
        statement = self._calculator_only(statement)

        # Additional filters based on provided parameters
        if years:
            statement = statement.where(col(CarbonReport.year).in_(years))
        if overall_status is not None:
            statement = statement.where(
                col(CarbonReport.overall_status) == int(overall_status)
            )
        if search:
            search_term = f"%{search.strip().lower()}%"
            statement = statement.where(
                or_(
                    func.lower(Unit.name).like(search_term),
                    func.lower(Unit.institutional_code).like(search_term),
                )
            )
        if modules:
            module_conditions: list[Any] = []
            for mod in modules:
                if ":" in mod:
                    module_type_name, status_str = mod.split(":", 1)
                    if module_type_name not in ModuleTypeEnum.__members__:
                        raise ValueError(
                            f"Invalid module type in modules filter: {module_type_name}"
                        )
                    try:
                        status_int = int(status_str)
                    except ValueError as exc:
                        raise ValueError(
                            f"Invalid status in modules filter (must be integer): "
                            f"{status_str}"
                        ) from exc
                    module_type = ModuleTypeEnum[module_type_name].value
                    module_conditions.append(
                        (col(CarbonReportModule.module_type_id) == module_type)
                        & (col(CarbonReportModule.status) == status_int)
                    )
                else:
                    module_type_name = mod
                    if module_type_name not in ModuleTypeEnum.__members__:
                        raise ValueError(
                            f"Invalid module type in modules filter: {module_type_name}"
                        )
                    module_type = ModuleTypeEnum[module_type_name].value
                    module_conditions.append(
                        col(CarbonReportModule.module_type_id) == module_type
                    )
            statement = statement.where(or_(*module_conditions))
        if hierarchy_unit_ids is not None:
            statement = statement.where(col(Unit.id).in_(hierarchy_unit_ids))

        cursor = await self.session.stream(statement)
        async for partition in cursor.partitions(500):
            for row in partition:
                data = row.data or {}

                last_update_iso = None
                if row.module_last_updated is not None:
                    last_update_iso = datetime.fromtimestamp(
                        row.module_last_updated, tz=UTC
                    ).strftime("%Y-%m-%dT%H:%M:%SZ")

                report.append(
                    {
                        "unit_id": row.unit_id,
                        "data_entry_type": DataEntryTypeEnum(
                            row.data_entry_type_id
                        ).name,
                        "year": row.year,
                        "unit_institutional_id": row.unit_institutional_id,
                        "unit_path_name": row.unit_path_name,
                        "principal_user": row.principal_user_name or "",
                        "last_update": last_update_iso,
                        "data_entry_id": row.data_entry_id,
                        **data,
                        "kg_co2eq": row.kg_co2eq,
                    }
                )

        return report

    async def get_results_report(
        self,
        path_affiliation: list[str] | None = None,
        path_lvl4: list[str] | None = None,
        is_global: bool = True,
        scope_cfs: set[str] | None = None,
        overall_status: ModuleStatus | None = None,
        search: str | None = None,
        years: list[int] | None = None,
    ) -> list[dict]:
        """Get a report of carbon report results aggregated at the unit-year level,
        including scope totals and breakdowns by emission type.

        Args:
            path_affiliation: Optional list of affiliation filters (unit names or IDs)
            path_lvl4: Optional list of hierarchy level 4 filters (unit names or IDs)
            overall_status: Optional filter for report-level completion status.
            search: Optional search term to filter results.
            years: Optional filter for specific years (e.g., [2024, 2025])

        Returns:
            A list of dictionaries containing year, unit info, scope1/2/3 totals,
            and breakdown by emission type.
        """
        hierarchy_unit_ids = await self._resolve_hierarchy_unit_ids(
            path_affiliation=path_affiliation,
            path_lvl4=path_lvl4,
            is_global=is_global,
            scope_cfs=scope_cfs,
        )
        # If hierarchy filters were provided but matched no units, return no results.
        if hierarchy_unit_ids is not None and not hierarchy_unit_ids:
            return []

        report: list[dict] = []

        columns: list[Any] = [
            col(CarbonReport.year),
            col(Unit.institutional_id).label("unit_institutional_id"),
            col(Unit.path_name).label("unit_path_name"),
            col(CarbonReport.stats),
        ]
        statement = (
            select(*columns)
            .join(Unit, Unit.id == CarbonReport.unit_id)
            .order_by(CarbonReport.id)
        )
        statement = self._calculator_only(statement)
        if years:
            statement = statement.where(col(CarbonReport.year).in_(years))
        if overall_status is not None:
            statement = statement.where(
                col(CarbonReport.overall_status) == int(overall_status)
            )
        if search:
            search_term = f"%{search.strip().lower()}%"
            statement = statement.where(
                or_(
                    func.lower(Unit.name).like(search_term),
                    func.lower(Unit.institutional_code).like(search_term),
                )
            )
        if hierarchy_unit_ids is not None:
            statement = statement.where(col(Unit.id).in_(hierarchy_unit_ids))

        cursor = await self.session.stream(statement)
        async for partition in cursor.partitions(500):
            for row in partition:
                stats = row.stats if isinstance(row.stats, dict) else {}
                buckets = stats.get("buckets") or {}
                category_totals = {
                    column: sum(
                        (buckets.get(key) or {}).get("total_kg", 0) or 0
                        for key in bucket_keys
                    )
                    for column, bucket_keys in RESULTS_REPORT_COLUMNS.items()
                }
                report.append(
                    {
                        "year": row.year,
                        "unit_institutional_id": row.unit_institutional_id,
                        "unit_path_name": row.unit_path_name,
                        "scope1": stats.get("scope1"),
                        "scope2": stats.get("scope2"),
                        "scope3": stats.get("scope3"),
                        "total": stats.get("total"),
                        **category_totals,
                    }
                )

        return report

    def _map_module_id_to_name(self, module_type_id: int | None) -> str:
        """Helper to map internal IDs to the display names used in UI."""
        if not module_type_id:
            return "—"
        # Map based on your ModuleTypeEnum/metadata
        return f"{ModuleTypeEnum(module_type_id).name}"
