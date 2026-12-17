"""Module / data-entry API endpoints, identity-addressed by carbon report.

All operations address a report directly: ``/{carbon_report_id}/modules/
{module_id}/...`` (mounted under ``/carbon-reports``). The unit/year natural
key survives as one lookup — ``GET /carbon-reports/unit/{unit_id}/year/{year}/``
— after which every call carries the report id ("lookup once, then identity").
"""

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.logging import _sanitize_for_log as sanitize
from app.core.logging import get_logger
from app.core.policy import (
    check_module_permission_for_report,
    check_module_permission_for_unit,
    get_module_permission_decision,
    has_global_or_principal_access_for_unit,
    require_plan_scope_for_report,
)
from app.core.tools import Tool, require_tool
from app.models.carbon_project import CarbonProject
from app.models.carbon_report import CarbonReportType
from app.models.data_entry import DataEntryTypeEnum
from app.models.module_type import (
    MODULE_TYPE_TO_DATA_ENTRY_TYPES,
    ModuleTypeEnum,
)
from app.models.unit import Unit
from app.models.user import GlobalScope, User
from app.modules.emissions.taxonomy import EmissionType
from app.modules.headcount import (
    HeadcountItemResponse,
    HeadcountMemberDropdownItem,
)
from app.repositories.data_entry_repo import UnknownSortField
from app.schemas.carbon_report import CarbonReportModuleRead, CarbonReportRead
from app.schemas.carbon_report_response import (
    ModuleResponse,
    ModuleTotals,
    SubmoduleResponse,
    TripsMapResponse,
)
from app.schemas.data_entry import (
    DataEntryResponse,
)
from app.schemas.user import UserRead
from app.schemas.write_scope import WriteScope
from app.services.carbon_report_module_service import CarbonReportModuleService
from app.services.carbon_report_service import CarbonReportService
from app.services.data_entry_emission_service import DataEntryEmissionService
from app.services.data_entry_service import SIMULATOR_REPORT_TYPES, DataEntryService
from app.utils.factor_year import resolve_factor_year
from app.utils.request_context import extract_ip_address, extract_route_payload
from app.workflows.carbon_report_module import CarbonReportModuleWorkflow
from app.workflows.embodied_energy import EmbodiedEnergyWorkflow

logger = get_logger(__name__)
router = APIRouter()

# TODO: don't forget to update stats of carbon_report_module
# on batch/create/update/delete


def _module_type_from_slug(module_id: str) -> ModuleTypeEnum:
    """Map a URL module slug (e.g. 'professional-travel') to its enum."""
    module_key = module_id.replace("-", "_")
    try:
        return ModuleTypeEnum[module_key]
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown module: {module_id}",
        ) from exc


def _entry_type_from_slug(submodule_id: str) -> DataEntryTypeEnum:
    """Map a URL submodule slug (e.g. 'external-clouds') to its enum."""
    try:
        return DataEntryTypeEnum[submodule_id.replace("-", "_")]
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Submodule {submodule_id} not found",
        ) from exc


async def resolve_report_module(
    carbon_report_id: int,
    module_id: str,
    db: AsyncSession,
    current_user: User,
    action: str = "view",
) -> tuple[CarbonReportRead, CarbonReportModuleRead]:
    """Resolve identity addressing: the report and its module for a type.

    Thin projection of :func:`resolve_write_scope` so both share one
    resolution path — see there for the plan-scoping semantics.
    """
    scope = await resolve_write_scope(
        carbon_report_id, module_id, db, current_user, action
    )
    return scope.report, scope.module


async def resolve_write_scope(
    carbon_report_id: int,
    module_id: str,
    db: AsyncSession,
    current_user: User,
    action: str = "edit",
) -> WriteScope:
    """Resolve the report, its module, and whether it is a Simulator report.

    When the report belongs to a Simulator Plan project, plan scoping is
    enforced on top of the module permission checks the routes perform:
    unshared plans are invisible to non-creators, shared plans are editable by
    every unit member.

    The Simulator flag is kept rather than recomputed: plan scoping has to load
    the project anyway, and that one fact is what ``is_simulator_module``
    otherwise needed its own three-table JOIN to answer (#2050 J4).

    Args:
        carbon_report_id: The addressed carbon report (any project type —
            Calculator, Explore or Plan; the report pins unit and year).
        module_id: URL module slug (e.g. 'headcount', 'professional-travel').
        db: Database session.
        current_user: The authenticated user (for plan scoping).
        action: ``"view"`` or ``"edit"`` — the intent of the calling route.

    Returns:
        The resolved :class:`WriteScope`.

    Raises:
        HTTPException: 404 when the report or module does not exist, 403 when
            plan scoping rejects the action.
    """
    report = await CarbonReportService(db).get(carbon_report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Carbon report not found",
        )
    project = await require_plan_scope_for_report(db, current_user, report, action)
    module_type = _module_type_from_slug(module_id)
    module = await CarbonReportModuleService(db).get_module(
        carbon_report_id, int(module_type)
    )
    if module is None or module.id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Carbon report module not found for "
                f"carbon_report_id={carbon_report_id}, module={module_id}"
            ),
        )
    return WriteScope(
        report=report,
        module=module,
        is_simulator=(
            project is not None and project.carbon_report_type in SIMULATOR_REPORT_TYPES
        ),
    )


async def _is_explore_report(db: AsyncSession, report: CarbonReportRead) -> bool:
    """Whether ``report`` is a Simulator Explore sandbox.

    The project row is already in the session identity map — the module
    permission gate loaded it moments earlier — so this is not a second query.
    """
    if report.carbon_project_id is None:
        return False
    project = await db.get(CarbonProject, report.carbon_project_id)
    return (
        project is not None
        and project.carbon_report_type == CarbonReportType.SIMULATOR_EXPLORE
    )


async def _get_professional_travel_institutional_id_filter(
    *,
    db: AsyncSession,
    report: CarbonReportRead,
    current_user: User,
    data_entry_type_id: DataEntryTypeEnum,
) -> str | None:
    """Return the institutional scope for professional-travel data access.

    ``None`` means no own-rows filter. An Explore sandbox is private to its
    creator (#2293), so every travel row in it is already the caller's own —
    and the roster-less sandbox stamps the "other traveler" sentinel on new
    trips, which an own-rows filter would hide from the standard user who
    just added them (#2752).
    """
    is_travel_type = data_entry_type_id in (
        DataEntryTypeEnum.plane,
        DataEntryTypeEnum.train,
    )
    if not is_travel_type:
        return None
    if await _is_explore_report(db, report):
        return None

    unit = await db.get(Unit, report.unit_id)
    has_full_access = _has_global_or_principal_access_for_unit(
        current_user=current_user,
        unit=unit,
    )
    if has_full_access:
        return None

    if current_user.institutional_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Professional travel data is only available to principal/global "
                "users or users with an institutional scope."
            ),
        )

    return current_user.institutional_id


def _hide_planner_snapshots_for_viewer(
    report: CarbonReportRead,
    module_type: ModuleTypeEnum,
    current_user: User,
    unit: Unit | None,
) -> bool:
    """Whether the reference-year prefill is hidden from this viewer (#1983).

    Grant Proposal reports only: standard users get the input forms but not
    the unit's reference-year snapshot rows. Professional travel is the
    exception — its own-rows filter already narrows the snapshot to the
    caller's own trips, which they are meant to see.
    """
    return (
        bool(report.is_grant)
        and module_type != ModuleTypeEnum.professional_travel
        and not _has_global_or_principal_access_for_unit(
            current_user=current_user,
            unit=unit,
        )
    )


def _module_totals(
    stats: dict | None, *, is_headcount: bool, hide_planner_snapshots: bool
) -> ModuleTotals:
    """Headline figures read off the persisted module stats (#2706).

    No live aggregate: the pipeline and every interactive write persist
    ``carbon_report_modules.stats``, so the GET only reads. Stats written
    before #2706 lack the headline keys — a loud 503 until the admin
    recompute-stats trigger has re-derived them, never a silent zero.
    """
    total_kg: float | None = None
    total_fte: float | None = None
    if stats is not None and is_headcount:
        total_fte = stats["total_fte"]
    if stats is not None and not is_headcount:
        try:
            total_kg = stats["total_excluding_additional"]
            if hide_planner_snapshots:
                total_kg -= stats["planner_snapshot_kg"]
        except KeyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Module stats predate #2706 — run the admin "
                    "recompute-stats trigger to re-derive them"
                ),
            ) from exc
    return ModuleTotals(
        total_kg_co2eq=total_kg,
        total_tonnes_co2eq=total_kg / 1000.0 if total_kg is not None else None,
        total_annual_consumption_kwh=None,
        total_annual_fte=total_fte,
    )


def _has_global_or_principal_access_for_unit(
    current_user: User,
    unit: Unit | None,
) -> bool:
    """Return whether the user has global or principal access for the unit."""
    return has_global_or_principal_access_for_unit(current_user, unit)


async def get_request_context(request: Request) -> dict:
    """Helper to extract request context for logging and auditing."""
    # This function can be expanded to include more contextual information as needed
    return {
        "ip_address": extract_ip_address(request),
        "route_path": request.url.path,
        "route_payload": await extract_route_payload(request),
    }


async def get_module_id_for_unit_year(
    unit_id: int,
    year: int,
    module_type_id: ModuleTypeEnum,
    db: AsyncSession,
) -> int:
    """Natural-key lookup of a Calculator module id for a unit/year.

    Only used where identity addressing cannot apply: aggregating OTHER
    units into a combined view (the caller's own module comes from the
    addressed report). This is a Calculator-only Results feature, so the
    other units resolve their Calculator module.

    Raises HTTPException(404) when the unit has no such module — the service
    signals this with ``ValueError``, which the combined-units loop expects
    as an HTTPException so the unit drops out of the aggregate.
    """
    try:
        carbon_report_module = await CarbonReportModuleService(
            db
        ).get_carbon_report_by_year_and_unit(
            unit_id=unit_id,
            year=year,
            module_type_id=ModuleTypeEnum(module_type_id),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Carbon report module not found for unit_id={unit_id}, year={year}",
        ) from exc
    if carbon_report_module.id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Carbon report module not found for unit_id={unit_id}, year={year}",
        )
    return carbon_report_module.id


@router.get("/{carbon_report_id}/modules/{module_id}", response_model=ModuleResponse)
async def get_module(
    carbon_report_id: int,
    module_id: str,  # Module identifier
    preview_limit: int = Query(
        default=20, ge=0, le=100, description="Items per submodule"
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get module data with equipment and emissions.

    Returns equipment items grouped by submodule with pre-calculated
    emissions from the database. Preview mode returns limited items
    per submodule.

    Args:
        carbon_report_id: The addressed carbon report (pins unit and year)
        module_id: Module identifier
        preview_limit: Max items per submodule (default 20, max 100)
        db: Database session
        current_user: Authenticated user

    Returns:
        ModuleResponse with submodules, items, and calculated totals
    """
    logger.info(
        f"GET module: module_id={sanitize(module_id)}, "
        f"carbon_report_id={sanitize(carbon_report_id)}, "
        f"preview_limit={sanitize(preview_limit)}"
    )
    module_key = module_id.replace("-", "_")
    report, module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user
    )
    unit = await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="view",
        db=db,
        report=report,
    )
    carbon_report_module_id = module.id
    travel_institutional_id_filter: str | None = None
    is_travel_module = ModuleTypeEnum[module_key] == ModuleTypeEnum.professional_travel
    # Explore sandboxes are per-user already — no own-rows filter (#2752).
    if is_travel_module and not await _is_explore_report(db, report):
        if not _has_global_or_principal_access_for_unit(
            current_user=current_user,
            unit=unit,
        ):
            travel_institutional_id_filter = current_user.institutional_id
    hide_for_viewer = _hide_planner_snapshots_for_viewer(
        report, ModuleTypeEnum[module_key], current_user, unit
    )

    module_data = await DataEntryService(db).get_module_data(
        carbon_report_module_id=carbon_report_module_id,
        travel_institutional_id_filter=travel_institutional_id_filter,
        exclude_planner_snapshots=hide_for_viewer,
    )

    module_data.stats = module.stats
    module_data.totals = _module_totals(
        module.stats,
        is_headcount=module_id == "headcount",
        hide_planner_snapshots=hide_for_viewer,
    )
    if not module_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Module not found",
        )
    return module_data


@router.get(
    "/{carbon_report_id}/modules/{module_id}/stats-by-class",
)
async def get_stats_by_class(
    carbon_report_id: int,
    module_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list:
    """Get travel emissions aggregated by travel category and cabin_class.

    Returns treemap-format data for charts.
    """
    report, module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user
    )
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="view",
        db=db,
        report=report,
    )

    stats = await DataEntryEmissionService(db).get_travel_stats_by_class(
        carbon_report_module_id=module.id,
    )
    return stats


# Configuration for the generic top-class breakdown endpoint.
# Maps module type → JSON data field to group by.
_MODULE_TOP_CLASS_GROUP_FIELD: dict[ModuleTypeEnum, str] = {
    ModuleTypeEnum.equipment: "equipment_class",
    ModuleTypeEnum.purchase: "purchase_institutional_code",
    ModuleTypeEnum.research_facilities: "researchfacility_name",
}

# Per data-entry-type overrides of the group field. Animal facility bars
# segment by facility type (rodent / fish) rather than by facility name.
# Centralized purchases carry no institutional code — their factor key is
# the free-text product name.
_MODULE_TOP_CLASS_GROUP_FIELD_OVERRIDES: dict[
    ModuleTypeEnum, dict[DataEntryTypeEnum, str]
] = {
    ModuleTypeEnum.research_facilities: {
        DataEntryTypeEnum.animal_facilities: "researchfacility_type",
    },
    ModuleTypeEnum.purchase: {
        DataEntryTypeEnum.purchases_centralized: "name",
    },
}

# Splits one data entry type into several bars by emission type. Research
# facilities share a single data entry type; IT vs non-IT only exists at the
# emission-type level, so a DET-level grouping alone yields a single bar.
_MODULE_TOP_CLASS_EMISSION_SPLITS: dict[
    ModuleTypeEnum, dict[DataEntryTypeEnum, tuple[tuple[str, EmissionType], ...]]
] = {
    ModuleTypeEnum.research_facilities: {
        DataEntryTypeEnum.research_facilities: (
            ("facilities", EmissionType.research_facilities__facilities),
            ("it_facilities", EmissionType.research_facilities__it_facilities),
        ),
    },
}


@router.get(
    "/{carbon_report_id}/modules/{module_id}/top-class-breakdown",
)
async def get_top_class_breakdown(
    carbon_report_id: int,
    module_id: str,
    combine_unit_ids: list[int] = Query(default_factory=list),
    lang: str = Query(
        default="en",
        description="Locale for segment labels (#2401), e.g. 'fr'",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list:
    """Get emissions aggregated by subcategory with top 3 items per subcategory.

    Returns a list per subcategory, each containing the top 3 items (by
    emission) and a "rest" bucket. Works for any module configured in
    ``_MODULE_TOP_CLASS_GROUP_FIELD``.

    ``combine_unit_ids`` re-ranks the classes over the union of those units'
    entries plus the addressed report's, for the Results page's
    combined-units view (Calculator only — other units resolve by the
    natural key (unit, report year)).
    """
    report, module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user
    )
    year = report.year
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="view",
        db=db,
        report=report,
    )

    module_key = module_id.replace("-", "_")
    module_type = ModuleTypeEnum[module_key]

    group_field = _MODULE_TOP_CLASS_GROUP_FIELD.get(module_type)
    if group_field is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Top-class breakdown not supported for module '{module_id}'",
        )

    carbon_report_module_ids = [module.id]
    # A combined unit the caller cannot view, or that has no report this year,
    # drops out of the aggregate. Raising here would surface as a 403 and the
    # frontend turns any 403 into a hard redirect to /unauthorized.
    for combine_unit_id in dict.fromkeys(combine_unit_ids):
        if combine_unit_id == report.unit_id:
            continue
        try:
            # A combined unit adds its Calculator report (#3429).
            require_tool(Tool.CALCULATOR)
            await check_module_permission_for_unit(
                current_user=current_user,
                module_id=module_id,
                action="view",
                db=db,
                unit_id=combine_unit_id,
            )
            carbon_report_module_ids.append(
                await get_module_id_for_unit_year(
                    unit_id=combine_unit_id,
                    year=year,
                    module_type_id=module_type,
                    db=db,
                )
            )
        except HTTPException:
            logger.info(
                "Skipping combined unit in top-class breakdown",
                extra={
                    "unit_id": sanitize(combine_unit_id),
                    "module_id": sanitize(module_id),
                },
            )

    data_entry_types = MODULE_TYPE_TO_DATA_ENTRY_TYPES.get(module_type, [])

    # Partition data entry types by their effective group field so types with
    # an override (e.g. animal facilities grouped by rodent/fish type) are
    # aggregated separately, preserving the configured bar order.
    overrides = _MODULE_TOP_CLASS_GROUP_FIELD_OVERRIDES.get(module_type, {})
    field_groups: dict[str, list[DataEntryTypeEnum]] = {}
    for det in data_entry_types:
        field_groups.setdefault(overrides.get(det, group_field), []).append(det)

    splits = _MODULE_TOP_CLASS_EMISSION_SPLITS.get(module_type, {})
    svc = DataEntryEmissionService(db)
    stats = []
    for field, dets in field_groups.items():
        plain_dets = [det for det in dets if det not in splits]
        if plain_dets:
            stats.extend(
                await svc.get_top_class_breakdown(
                    carbon_report_module_ids=carbon_report_module_ids,
                    data_entry_types=plain_dets,
                    group_by_field=field,
                    report_year=int(year),
                )
            )
        for det in dets:
            for name, emission_type in splits.get(det, ()):
                groups = await svc.get_top_class_breakdown(
                    carbon_report_module_ids=carbon_report_module_ids,
                    data_entry_types=[det],
                    group_by_field=field,
                    report_year=int(year),
                    emission_type_ids=[emission_type.value],
                )
                for group in groups:
                    group["name"] = name
                stats.extend(groups)

    stats = await svc.enrich_breakdown_with_labels(
        breakdown=stats,
        data_entry_types=data_entry_types,
        group_by_field=group_field,
        lang=lang,
        report_year=int(year),
    )

    return stats


@router.get(
    "/{carbon_report_id}/modules/headcount/members",
    response_model=list[HeadcountMemberDropdownItem],
)
async def list_headcount_members(
    carbon_report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[HeadcountMemberDropdownItem]:
    """List headcount members with an institutional ID for traveler dropdowns.

    Args:
        carbon_report_id: The addressed carbon report (pins unit and year).
        db: Database session.
        current_user: Authenticated user.

    Returns:
        Members ordered by name, each with ``institutional_id`` and ``name``.
        Users with headcount access for this unit receive the full list;
        users with only professional_travel access receive only their own record.
    """
    report, module = await resolve_report_module(
        carbon_report_id, "headcount", db, current_user
    )
    # Load the unit up-front so we can scope the permission gate to its
    # institutional_id. Module permissions are stored as ``modules.X/{iid}``.
    unit = await db.get(Unit, report.unit_id)
    if unit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unit {report.unit_id} not found",
        )

    # Gate: must have headcount.view OR professional_travel.view (scoped to this
    # unit's institutional_id) to call this endpoint.
    travel_decision = await get_module_permission_decision(
        current_user,
        "professional-travel",
        "view",
        institutional_id=unit.institutional_id,
    )
    headcount_decision = await get_module_permission_decision(
        current_user,
        "headcount",
        "view",
        institutional_id=unit.institutional_id,
    )
    # Allow global-scope users (superadmin/backoffice) regardless of module permissions.
    # This prevents global roles from being blocked by the module-level gate while
    # still enforcing module permissions for non-global users.
    is_global = any(isinstance(r.on, GlobalScope) for r in current_user.roles)
    if not (
        is_global or headcount_decision.get("allow") or travel_decision.get("allow")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission denied: headcount.view or professional_travel.view "
            "required",
        )

    # Full access: global roles or principal of this specific unit.
    # NOTE: having headcount.view permission alone does NOT grant full access —
    # that permission is scope-blind (a principal for unit A also appears to have
    # headcount.view for unit B). The role check below is the authoritative guard.
    has_full_access = _has_global_or_principal_access_for_unit(
        current_user=current_user,
        unit=unit,
    )

    data_entry_service = DataEntryService(db)
    if has_full_access:
        rows = await data_entry_service.get_headcount_members(
            carbon_report_module_id=module.id,
        )
        return [HeadcountMemberDropdownItem(**row) for row in rows]

    # Standard / travel-only user: fetch only their own record
    user_iid = current_user.institutional_id
    if not user_iid:
        return []
    row = await data_entry_service.get_member_by_institutional_id(
        carbon_report_module_id=module.id,
        institutional_id=user_iid,
    )
    if row is None:
        return []
    return [HeadcountMemberDropdownItem(**row)]


@router.get(
    "/{carbon_report_id}/modules/professional-travel/trips-map",
    response_model=TripsMapResponse,
)
async def get_professional_travel_trips_map(
    carbon_report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TripsMapResponse:
    """Return plane + train trip legs with geographic coordinates.

    Powers the three Professional Travel maps (overall + per-mode). The
    frontend aggregates per map; the backend ships raw legs (one per
    ``DataEntry``). Legs missing origin/destination coords are dropped and
    counted in ``dropped_count``.

    Scope follows the same rules as ``get_submodule``: principals/superadmin
    see the unit's full data; standard users see only their own legs (via
    ``_get_professional_travel_institutional_id_filter``).
    """
    report, module = await resolve_report_module(
        carbon_report_id, "professional-travel", db, current_user
    )
    await check_module_permission_for_report(
        current_user=current_user,
        module_id="professional-travel",
        action="view",
        db=db,
        report=report,
    )

    # Use the train data_entry_type to drive the scoping helper — the helper
    # only cares that the type is plane or train (it short-circuits otherwise),
    # so either works and the filter applies to both modes uniformly inside
    # the repo method.
    institutional_id_filter = await _get_professional_travel_institutional_id_filter(
        db=db,
        report=report,
        current_user=current_user,
        data_entry_type_id=DataEntryTypeEnum.train,
    )

    return await DataEntryService(db).get_professional_travel_trips_map(
        carbon_report_module_id=module.id,
        institutional_id_filter=institutional_id_filter,
    )


@router.get(
    "/{carbon_report_id}/modules/{module_id}/{submodule_id}",
    response_model=SubmoduleResponse,
)
async def get_submodule(
    carbon_report_id: int,
    module_id: str,
    submodule_id: str,
    page: int = Query(default=1, ge=1, description="Page number"),
    limit: int = Query(default=100, le=1000, description="Items per page"),
    sort_by: str = Query(default="id", description="Field to sort by"),
    sort_order: str = Query(default="asc", description="Sort order: 'asc' or 'desc'"),
    filter: str | None = Query(
        default=None, description="Filter string to search in name or display_name"
    ),
    lang: str = Query(
        default="en",
        description=(
            "Locale for the search filter (#2401/#2516): a translatable "
            "field also matches its translated label, e.g. lang=fr "
            "'serveur' matches equipment_class_fr='serveur' (stored "
            "equipment_class='server')."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get paginated data for a single submodule.

    Args:
        carbon_report_id: The addressed carbon report (pins unit and year)
        module_id: Module identifier
        submodule_id: Submodule ID (e.g., 'sub_scientific')
        page: Page number (1-indexed)
        limit: Items per page (max 100)
        sort_by: Field name to sort by (e.g., 'id', 'name', 'kg_co2eq', 'annual_kwh')
        sort_order: Sort order ('asc' or 'desc'), defaults to 'asc'
        db: Database session
        current_user: Authenticated user

    Returns:
        SubmoduleResponse with paginated items and summary
    """
    report, module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user
    )
    unit = await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="view",
        db=db,
        report=report,
    )

    logger.info(
        f"GET submodule: module_id={sanitize(module_id)}, "
        f"carbon_report_id={sanitize(carbon_report_id)}, "
        f"submodule_id={sanitize(submodule_id)}, page={sanitize(page)}, "
        f"limit={sanitize(limit)}, sort_by={sanitize(sort_by)}, "
        f"sort_order={sanitize(sort_order)}"
    )

    # Calculate offset from page number
    offset = (page - 1) * limit

    # Fetch submodule data from database
    data_entry_type_id = _entry_type_from_slug(submodule_id).value
    institutional_id_filter = await _get_professional_travel_institutional_id_filter(
        db=db,
        report=report,
        current_user=current_user,
        data_entry_type_id=DataEntryTypeEnum(data_entry_type_id),
    )
    exclude_planner_snapshots = _hide_planner_snapshots_for_viewer(
        report, _module_type_from_slug(module_id), current_user, unit
    )
    factor_year = await resolve_factor_year(db, report)

    try:
        submodule_data = await DataEntryService(db).get_submodule_data(
            carbon_report_module_id=module.id,
            data_entry_type_id=data_entry_type_id,
            limit=limit,
            offset=offset,
            sort_by=sort_by,
            sort_order=sort_order,
            filter=filter,
            institutional_id_filter=institutional_id_filter,
            exclude_planner_snapshots=exclude_planner_snapshots,
            factor_year=factor_year,
            lang=lang,
        )
    except UnknownSortField as exc:
        # Only this one: sort_by comes straight from the query string, so an
        # unknown column is a 400. Every other ValueError in this call path —
        # notably pydantic's ValidationError on a corrupt stored row — must
        # stay a 500 so it surfaces in error dashboards.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    if not submodule_data:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submodule not found",
        )
    logger.info(
        f"Submodule data returned: {len(submodule_data.items)} items "
        f"(total: {submodule_data.count}, page: {sanitize(page)})"
    )

    return submodule_data


@router.get(
    "/{carbon_report_id}/modules/{module_id}/{submodule_id}/check-unique",
)
async def check_unique(
    carbon_report_id: int,
    module_id: str,
    submodule_id: str,
    field: str = Query(..., description="JSON data field to check uniqueness for"),
    value: str = Query(..., description="Value to check"),
    exclude_id: int | None = Query(
        default=None, description="Entry ID to exclude (for PATCH pre-validation)"
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Check whether a data field value is unique within a submodule.

    Intended to be called from the form before submitting a PATCH (or POST)
    so the UI can surface a duplicate error before the round-trip.

    Args:
        carbon_report_id: The addressed carbon report (pins unit and year).
        module_id: Module identifier.
        submodule_id: Submodule identifier.
        field: JSON key inside ``data`` to check (e.g. ``user_institutional_id``).
        value: The value that must be unique.
        exclude_id: ID of the entry being edited — excluded from the duplicate scan.

    Returns:
        ``{"unique": true}`` when the value is available,
        ``{"unique": false}`` when a conflict exists.
    """
    report, module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user
    )
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="view",
        db=db,
        report=report,
    )

    data_entry_type_id = _entry_type_from_slug(submodule_id).value

    is_unique = await DataEntryService(db).check_json_field_unique(
        carbon_report_module_id=module.id,
        data_entry_type_id=data_entry_type_id,
        field=field,
        value=value,
        exclude_id=exclude_id,
    )
    return {"unique": is_unique}


@router.post(
    "/{carbon_report_id}/modules/{module_id}/{submodule_id}",
    response_model=DataEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create(
    carbon_report_id: int,
    module_id: str,
    submodule_id: str,
    item_data: dict,  # Accept raw dict instead of Union to avoid ambiguous parsing
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create new equipment item.

    Args:
        carbon_report_id: The addressed carbon report (pins unit and year)
        module_id: Module identifier
        submodule_id: Submodule identifier
        item_data: Equipment creation data
        db: Database session
        current_user: Authenticated user

    Returns:
         with created equipment
    """
    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current user ID is required to create item",
        )
    # #2050 J4: one resolution, carried through the whole write instead of
    # four services re-deriving the same three rows.
    scope = await resolve_write_scope(
        carbon_report_id, module_id, db, current_user, action="edit"
    )
    report, carbon_report_module = scope.report, scope.module
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="edit",
        db=db,
        report=report,
    )

    logger.info(
        f"POST item: carbon_report_id={sanitize(carbon_report_id)}, "
        f"module_id={sanitize(module_id)}, user={sanitize(current_user.id)}"
    )

    data_entry_type = _entry_type_from_slug(submodule_id)
    data_entry_type_id = data_entry_type.value
    request_context = await get_request_context(request)

    response = await CarbonReportModuleWorkflow(db).create(
        carbon_report_module=carbon_report_module,
        data_entry_type_id=data_entry_type_id,
        item_data=item_data,
        current_user=UserRead.model_validate(current_user),
        request_context=request_context,
        background_tasks=background_tasks,
        scope=scope,
    )
    await EmbodiedEnergyWorkflow(db).post_create(
        carbon_report_module,
        response,
        current_user=UserRead.model_validate(current_user),
        request_context=request_context,
        background_tasks=background_tasks,
    )
    return response


@router.get(
    "/{carbon_report_id}/modules/{module_id}/{submodule_id}/{item_id}",
    response_model=HeadcountItemResponse | DataEntryResponse,
)
async def get(
    carbon_report_id: int,
    module_id: str,
    submodule_id: str,
    item_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report, _module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user
    )
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="view",
        db=db,
        report=report,
    )

    logger.info(
        f"GET item: carbon_report_id={sanitize(carbon_report_id)}, "
        f"module_id={sanitize(module_id)}, item_id={sanitize(item_id)}"
    )
    data_entry_type = _entry_type_from_slug(submodule_id)
    institutional_id_filter = await _get_professional_travel_institutional_id_filter(
        db=db,
        report=report,
        current_user=current_user,
        data_entry_type_id=data_entry_type,
    )
    item: HeadcountItemResponse | DataEntryResponse
    try:
        item = await DataEntryService(db).get(
            item_id,
            _module.id,
            data_entry_type.value,
            institutional_id_filter=institutional_id_filter,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    logger.info(f"Retrieved item {sanitize(item_id)}")

    return item


@router.patch(
    "/{carbon_report_id}/modules/{module_id}/{submodule_id}/{item_id}",
    response_model=HeadcountItemResponse | DataEntryResponse,
)
async def update(
    carbon_report_id: int,
    module_id: str,
    # submodule_id is dataEntryType e.g 'external_clouds' or 'it'
    submodule_id: str,
    item_id: int,
    item_data: dict,  # Accept raw dict instead of Union to avoid ambiguous parsing
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report, carbon_report_module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user, action="edit"
    )
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="edit",
        db=db,
        report=report,
    )

    logger.info(
        f"PATCH item: carbon_report_id={sanitize(carbon_report_id)}, "
        f"module_id={sanitize(module_id)}, "
        f"item_id={sanitize(item_id)}, "
        f"user={sanitize(current_user.id)}"
    )
    data_entry_type = _entry_type_from_slug(submodule_id)
    data_entry_type_id = data_entry_type.value
    institutional_id_filter = await _get_professional_travel_institutional_id_filter(
        db=db,
        report=report,
        current_user=current_user,
        data_entry_type_id=data_entry_type,
    )

    request_context = await get_request_context(request)

    response = await CarbonReportModuleWorkflow(db).update(
        carbon_report_module=carbon_report_module,
        data_entry_type_id=data_entry_type_id,
        item_id=item_id,
        item_data=item_data,
        current_user=UserRead.model_validate(current_user),
        request_context=request_context,
        background_tasks=background_tasks,
        institutional_id_filter=institutional_id_filter,
    )
    await EmbodiedEnergyWorkflow(db).post_update(
        carbon_report_module,
        response,
        current_user=UserRead.model_validate(current_user),
        request_context=request_context,
        background_tasks=background_tasks,
    )
    return response


@router.delete(
    "/{carbon_report_id}/modules/{module_id}/{submodule_id}/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete(
    carbon_report_id: int,
    module_id: str,
    submodule_id: str,
    item_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report, carbon_report_module = await resolve_report_module(
        carbon_report_id, module_id, db, current_user, action="edit"
    )
    await check_module_permission_for_report(
        current_user=current_user,
        module_id=module_id,
        action="edit",
        db=db,
        report=report,
    )

    if current_user.id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current user ID is required to delete item",
        )
    logger.info(
        f"DELETE item: carbon_report_id={sanitize(carbon_report_id)}, "
        f"module_id={sanitize(module_id)}, "
        f"item_id={sanitize(item_id)}, "
        f"user={sanitize(current_user.id)}"
    )
    data_entry_type = _entry_type_from_slug(submodule_id)
    institutional_id_filter = await _get_professional_travel_institutional_id_filter(
        db=db,
        report=report,
        current_user=current_user,
        data_entry_type_id=data_entry_type,
    )
    try:
        request_context = await get_request_context(request)

        await CarbonReportModuleWorkflow(db).delete(
            carbon_report_module=carbon_report_module,
            data_entry_type_id=data_entry_type.value,
            data_entry_id=item_id,
            current_user=UserRead.model_validate(current_user),
            request_context=request_context,
            background_tasks=background_tasks,
            institutional_id_filter=institutional_id_filter,
        )
        await EmbodiedEnergyWorkflow(db).post_delete(
            carbon_report_module,
            data_entry_type.value,
            current_user=UserRead.model_validate(current_user),
            request_context=request_context,
            background_tasks=background_tasks,
        )
    except HTTPException:
        # Re-raise HTTP exceptions (404, 403, etc.) from services
        raise
    except PermissionError as e:
        logger.warning(
            f"Permission error during deletion of item_id={sanitize(item_id)}: {str(e)}"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        ) from e
    except Exception as e:
        logger.error(
            f"Unexpected error during deletion of item_id={sanitize(item_id)}: "
            f"{str(e)}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete item: {str(e)}",
        ) from e
    logger.info(f"Deleted item {sanitize(item_id)}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
