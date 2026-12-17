"""Unit tests for the workspace-home aggregate endpoint.

Focus:
- a missing carbon report 404s instead of being silently created.
- the home year configuration carries ``min_configurable_year``.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

import app.api.v1.workspace_home as wh_module
from app.core.config import get_settings
from app.core.tools import Tool


def _db(module_state_rows=None):
    db = MagicMock()
    db.commit = AsyncMock()
    db.get = AsyncMock(return_value=MagicMock())  # unit lookup
    result = MagicMock()
    result.all.return_value = module_state_rows or [(1, 2)]
    db.execute = AsyncMock(return_value=result)
    return db


def _report(report_id: int = 42):
    return SimpleNamespace(
        id=report_id,
        unit_id=1,
        year=2025,
        carbon_project_id=1,
        stats={"buckets": {}, "total": 41000.0, "total_fte": 3.0},
    )


def _patch_common(monkeypatch, *, existing_report):
    """Stub every collaborator; return the mock report service for assertions."""
    report_service = MagicMock()
    report_service.get_by_unit_and_year = AsyncMock(return_value=existing_report)
    report_service.create = AsyncMock(return_value=_report())

    monkeypatch.setattr(wh_module, "require_unit_access", MagicMock())
    monkeypatch.setattr(wh_module, "CarbonReportService", lambda _db: report_service)
    monkeypatch.setattr(
        wh_module,
        "build_home_year_configuration",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        wh_module,
        "build_validated_totals",
        AsyncMock(return_value={"total_tonnes_co2eq": 6.1, "total_fte": 3.0}),
    )
    return report_service


@pytest.mark.asyncio
async def test_missing_report_returns_404(monkeypatch):
    db = _db()
    report_service = _patch_common(monkeypatch, existing_report=None)

    with pytest.raises(HTTPException) as exc_info:
        await wh_module.get_workspace_home(
            unit_id=1, year=2025, db=db, current_user=MagicMock()
        )

    assert exc_info.value.status_code == 404
    report_service.create.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_home_year_config_carries_min_configurable_year():
    # Regression: the workspace guard fans this slim payload into the frontend
    # yearConfig store, which hard-errors on any year-config response missing
    # ``min_configurable_year`` (#1204 follow-up).
    db = MagicMock()
    result = MagicMock()
    result.first.return_value = SimpleNamespace(year=2025, config={"modules": {}})
    db.exec = AsyncMock(return_value=result)

    config = await wh_module.build_home_year_configuration(db, 2025, MagicMock())

    assert config is not None
    assert config.min_configurable_year == wh_module.settings.MIN_CONFIGURABLE_YEAR


@pytest.mark.asyncio
async def test_project_plans_are_filtered_by_plan_policy(monkeypatch):
    from app.models.user import OwnScope, Role, RoleName, User
    from app.schemas.simulator_plan import SimulatorPlanRead

    db = _db()
    unit = MagicMock()
    unit.institutional_id = "0184"
    db.get = AsyncMock(return_value=unit)
    _patch_common(monkeypatch, existing_report=_report())

    def _plan(plan_id, created_by, shared):
        return SimulatorPlanRead(
            id=plan_id,
            unit_id=1,
            name=f"p{plan_id}",
            created_by=created_by,
            is_viewable_by_unit_members=shared,
        )

    plan_service = MagicMock()
    plan_service.list_plans = AsyncMock(
        return_value=[_plan(1, 2, False), _plan(2, 1, True), _plan(3, 1, False)]
    )
    monkeypatch.setattr(wh_module, "SimulatorPlanService", lambda _db: plan_service)
    user = User(id=2, institutional_id="2", email="2@x")
    user.roles = [
        Role(role=RoleName.CO2_USER_STD, on=OwnScope(institutional_id="0184"))
    ]

    response = await wh_module.get_workspace_home(
        unit_id=1, year=2025, db=db, current_user=user
    )

    assert [p.id for p in response.project_plans] == [1, 2]
    assert "can_manage" not in SimulatorPlanRead.model_fields


@pytest.mark.asyncio
async def test_payload_carries_freshly_computed_permissions(monkeypatch):
    # Regression (#2607): the SPA snapshots permissions at login, so the guard
    # refreshes them from this payload. Recomputed per request from roles_raw,
    # never echoed back from the frontend.
    from app.models.user import OwnScope, Role, RoleName, User

    db = _db()
    unit = MagicMock()
    unit.institutional_id = "0184"
    db.get = AsyncMock(return_value=unit)
    _patch_common(monkeypatch, existing_report=_report())

    plan_service = MagicMock()
    plan_service.list_plans = AsyncMock(return_value=[])
    monkeypatch.setattr(wh_module, "SimulatorPlanService", lambda _db: plan_service)
    user = User(id=2, institutional_id="2", email="2@x")
    user.roles = [
        Role(role=RoleName.CO2_USER_STD, on=OwnScope(institutional_id="0184"))
    ]

    response = await wh_module.get_workspace_home(
        unit_id=1, year=2025, db=db, current_user=user
    )

    assert response.permissions == user.calculate_permissions()
    assert response.permissions["planner.plans/0184/own"] == ["view", "edit", "delete"]


def _home_call(monkeypatch):
    """A unit member's home load with no plan; returns (db, plan service, user)."""
    from app.models.user import OwnScope, Role, RoleName, User

    _patch_common(monkeypatch, existing_report=_report())
    plan_service = MagicMock()
    plan_service.list_plans = AsyncMock(return_value=[])
    monkeypatch.setattr(wh_module, "SimulatorPlanService", lambda _db: plan_service)
    db = _db()
    db.get = AsyncMock(return_value=MagicMock(institutional_id="0184"))
    user = User(id=2, institutional_id="2", email="2@x")
    user.roles = [
        Role(role=RoleName.CO2_USER_STD, on=OwnScope(institutional_id="0184"))
    ]
    return db, plan_service, user


@pytest.mark.asyncio
async def test_payload_lists_the_enabled_tools(monkeypatch):
    db, plan_service, user = _home_call(monkeypatch)
    monkeypatch.setattr(get_settings(), "TOOL_PLANNER_ENABLED", False)

    response = await wh_module.get_workspace_home(
        unit_id=1, year=2025, db=db, current_user=user
    )

    assert response.enabled_tools == [Tool.CALCULATOR, Tool.EXPLORER]
    # The plans of a Planner that is off are not read and not sent (#3429).
    assert response.project_plans == []
    plan_service.list_plans.assert_not_awaited()


@pytest.mark.asyncio
async def test_calculator_off_sends_no_calculator_figures(monkeypatch):
    # The report stays the anchor of the workspace, without its results.
    db, _plan_service, user = _home_call(monkeypatch)
    monkeypatch.setattr(get_settings(), "TOOL_CALCULATOR_ENABLED", False)

    response = await wh_module.get_workspace_home(
        unit_id=1, year=2025, db=db, current_user=user
    )

    assert response.carbon_report_id == 42
    assert response.stats == {}
    assert response.module_states == []
    assert Tool.CALCULATOR not in response.enabled_tools
    db.execute.assert_not_awaited()
