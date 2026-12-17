"""Unit tests for core policy module - authorization policy evaluation."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core.config import get_settings
from app.core.plan_policy import PlanPolicy
from app.core.policy import (
    _get_module_permission_path,
    check_module_permission,
    check_module_permission_for_report,
    is_module_permitted,
    query_policy,
    require_explore_ownership,
    require_plan_scope_for_report,
)
from app.models.carbon_project import CarbonProject
from app.models.carbon_report import CarbonReportType
from app.models.user import GlobalScope, OwnScope, Role, RoleName, UnitScope, User


def _plan_user(user_id: int, role: RoleName | None, iid: str = "0184") -> User:
    user = User(id=user_id, institutional_id=str(user_id), email=f"{user_id}@x")
    if role is None:
        user.roles = []
    elif role == RoleName.CO2_SUPERADMIN:
        user.roles = [Role(role=role, on=GlobalScope())]
    elif role == RoleName.CO2_USER_PRINCIPAL:
        user.roles = [Role(role=role, on=UnitScope(institutional_id=iid))]
    else:
        user.roles = [Role(role=role, on=OwnScope(institutional_id=iid))]
    return user


def _plan_unit(iid: str = "0184"):
    unit = MagicMock()
    unit.institutional_id = iid
    return unit


def _plan(created_by: int, *, shared: bool = False):
    plan = MagicMock()
    plan.created_by = created_by
    plan.is_viewable_by_unit_members = shared
    return plan


class TestGetModulePermissionPath:
    """Tests for _get_module_permission_path function."""

    def test_professional_travel_module(self):
        """Test mapping for professional-travel module."""
        result = _get_module_permission_path("professional-travel")
        assert result == "modules.professional_travel"

    def test_equipment_module(self):
        """Test mapping for equipment module."""
        result = _get_module_permission_path("equipment")
        assert result == "modules.equipment"

    def test_buildings_module(self):
        """Test mapping for buildings module."""
        result = _get_module_permission_path("buildings")
        assert result == "modules.buildings"

    def test_purchase_module(self):
        """Test mapping for purchase module."""
        result = _get_module_permission_path("purchase")
        assert result == "modules.purchase"

    def test_research_facilities_module(self):
        """Test mapping for research-facilities module."""
        result = _get_module_permission_path("research-facilities")
        assert result == "modules.research_facilities"

    def test_external_cloud_and_ai_module(self):
        """Test mapping for external-cloud-and-ai module."""
        result = _get_module_permission_path("external-cloud-and-ai")
        assert result == "modules.external_cloud_and_ai"

    def test_my_lab_module(self):
        """Test mapping for my-lab module (headcount)."""
        result = _get_module_permission_path("my-lab")
        assert result == "modules.headcount"

    def test_processes_module(self):
        """Test mapping for processes module."""
        result = _get_module_permission_path("process-emissions")
        assert result == "modules.process_emissions"

    def test_unknown_module_returns_default_path(self):
        """Test that unknown module ID returns default path."""
        result = _get_module_permission_path("unknown-module")
        assert result == "modules.unknown_module"

    def test_empty_string_returns_none(self):
        """Test that empty string module ID returns None."""
        result = _get_module_permission_path("")
        assert result is None

    def test_case_insensitive_module_id(self):
        """Test that module ID is case-insensitive."""
        # Mixed case should still map to the correct path
        result = _get_module_permission_path("Professional-Travel")
        assert (
            result == "modules.professional_travel"
        )  # Still maps to correct path due to lower() in mapping


class TestCheckModulePermission:
    """Tests for check_module_permission async function."""

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_allow(self, mock_query_policy):
        """Test check_module_permission when permission is granted."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = [
            Role(role=RoleName.CO2_USER_PRINCIPAL, on=UnitScope(institutional_id="123"))
        ]

        # Mock policy allows access
        mock_query_policy.return_value = {
            "allow": True,
            "reason": "Permission granted",
        }

        # Should not raise exception
        await check_module_permission(user, "professional-travel", "view")

        # Verify query_policy was called correctly
        mock_query_policy.assert_awaited_once()
        call_args = mock_query_policy.call_args
        assert call_args[0][0] == "authz/permission/check"
        assert call_args[0][1]["path"] == "modules.professional_travel"
        assert call_args[0][1]["action"] == "view"

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_deny(self, mock_query_policy):
        """Test check_module_permission when permission is denied."""
        user = MagicMock()
        user.id = "user-456"
        user.email = "test@example.com"
        user.roles = []

        # Mock policy denies access
        mock_query_policy.return_value = {
            "allow": False,
            "reason": "Insufficient permissions",
        }

        # Should raise HTTPException
        with pytest.raises(HTTPException) as exc_info:
            await check_module_permission(user, "equipment", "edit")

        assert exc_info.value.status_code == 403
        assert "Permission denied" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_check_module_permission_no_path_required(self):
        """Test check_module_permission for module without permission path."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = []

        # Module without permission requirement must not be allowed by default
        result = await is_module_permitted(user, "unknown-module", "view")
        assert result is False  # No permission specified, so access is denied

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_view_action(self, mock_query_policy):
        """Test check_module_permission with view action."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = [
            Role(role=RoleName.CO2_USER_PRINCIPAL, on=UnitScope(institutional_id="123"))
        ]

        mock_query_policy.return_value = {"allow": True}

        await check_module_permission(user, "buildings", "view")

        call_args = mock_query_policy.call_args
        assert call_args[0][1]["action"] == "view"

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_edit_action(self, mock_query_policy):
        """Test check_module_permission with edit action."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = [
            Role(role=RoleName.CO2_USER_PRINCIPAL, on=UnitScope(institutional_id="123"))
        ]

        mock_query_policy.return_value = {"allow": True}

        await check_module_permission(user, "purchase", "edit")

        call_args = mock_query_policy.call_args
        assert call_args[0][1]["action"] == "edit"

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_user_without_roles(self, mock_query_policy):
        """Test check_module_permission for user with None roles."""
        user = MagicMock()
        user.id = "user-789"
        user.email = "noroles@example.com"
        user.roles = None

        mock_query_policy.return_value = {
            "allow": False,
            "reason": "No roles assigned",
        }

        with pytest.raises(HTTPException) as exc_info:
            await check_module_permission(user, "professional-travel", "view")

        assert exc_info.value.status_code == 403

        # Verify roles were passed as empty list
        call_args = mock_query_policy.call_args
        assert call_args[0][1]["user"]["roles"] == []

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_different_modules(self, mock_query_policy):
        """Test check_module_permission with various modules."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = [
            Role(role=RoleName.CO2_USER_PRINCIPAL, on=UnitScope(institutional_id="123"))
        ]

        mock_query_policy.return_value = {"allow": True}

        modules = [
            ("professional-travel", "modules.professional_travel"),
            ("equipment", "modules.equipment"),
            ("my-lab", "modules.headcount"),
            ("external-cloud-and-ai", "modules.external_cloud_and_ai"),
        ]

        for module_id, expected_path in modules:
            await check_module_permission(user, module_id, "view")

            # Verify correct permission path was used
            call_args = mock_query_policy.call_args
            assert call_args[0][1]["path"] == expected_path

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_forwards_institutional_id(
        self, mock_query_policy
    ):
        """institutional_id kwarg must reach the policy via input_data so the
        scoped permission key (modules.X/iid) can be matched.
        """
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = [
            Role(
                role=RoleName.CO2_USER_PRINCIPAL,
                on=UnitScope(institutional_id="0184"),
            )
        ]

        mock_query_policy.return_value = {"allow": True}

        await check_module_permission(
            user, "headcount", "view", institutional_id="0184"
        )

        call_args = mock_query_policy.call_args
        assert call_args[0][1]["path"] == "modules.headcount"
        assert call_args[0][1]["institutional_id"] == "0184"
        assert call_args[0][1]["any_scope"] is False

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_forwards_any_scope(self, mock_query_policy):
        """any_scope kwarg must reach the policy via input_data (taxonomy path)."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = []

        mock_query_policy.return_value = {"allow": True}

        await check_module_permission(user, "headcount", "view", any_scope=True)

        call_args = mock_query_policy.call_args
        assert call_args[0][1]["any_scope"] is True
        assert call_args[0][1]["institutional_id"] is None

    @pytest.mark.asyncio
    @patch("app.core.policy.query_policy")
    async def test_check_module_permission_no_allow_key(self, mock_query_policy):
        """Test check_module_permission when policy returns no 'allow' key."""
        user = MagicMock()
        user.id = "user-123"
        user.email = "test@example.com"
        user.roles = [
            Role(role=RoleName.CO2_USER_PRINCIPAL, on=UnitScope(institutional_id="123"))
        ]

        # Policy returns dict without 'allow' key
        mock_query_policy.return_value = {"reason": "Unknown"}

        # Should raise exception (defaults to False when 'allow' is missing)
        with pytest.raises(HTTPException):
            await check_module_permission(user, "professional-travel", "view")


class TestQueryPolicyPermissionCheck:
    """Tests for query_policy with permission check policy."""

    @pytest.mark.asyncio
    async def test_query_policy_permission_check_with_user_object(self):
        """Test permission check policy with user dict and roles."""
        input_data = {
            "user": {
                "id": "user-123",
                "email": "test@example.com",
                "roles": [
                    {
                        "role": RoleName.CO2_USER_PRINCIPAL.value,
                        "on": {"kind": "unit", "institutional_id": "123"},
                    }
                ],
            },
            "path": "modules.professional_travel/123",
            "action": "view",
        }

        result = await query_policy("authz/permission/check", input_data)

        assert result["allow"] is True
        assert "Permission granted" in result["reason"]

    @pytest.mark.asyncio
    async def test_query_policy_permission_check_denied(self):
        """Test permission check policy when permission denied."""
        input_data = {
            "user": {
                "id": "user-456",
                "email": "test@example.com",
                "roles": [],
            },
            "path": "modules.professional_travel",
            "action": "edit",
        }

        result = await query_policy("authz/permission/check", input_data)

        assert result["allow"] is False
        assert "Permission denied" in result["reason"]

    @pytest.mark.asyncio
    async def test_query_policy_permission_check_missing_user(self):
        """Test permission check policy with missing user."""
        input_data = {
            "path": "modules.professional_travel",
            "action": "view",
        }

        result = await query_policy("authz/permission/check", input_data)

        assert result["allow"] is False
        assert "Missing user" in result["reason"]

    @pytest.mark.asyncio
    async def test_query_policy_permission_check_missing_path(self):
        """Test permission check policy with missing path."""
        input_data = {
            "user": {
                "id": "user-123",
                "email": "test@example.com",
                "roles": [],
            },
            "action": "view",
        }

        result = await query_policy("authz/permission/check", input_data)

        assert result["allow"] is False
        assert "missing" in result["reason"].lower()


class TestQueryPolicyDataFilter:
    """Tests for query_policy with data filter policies."""

    @pytest.mark.asyncio
    async def test_query_policy_data_list_global_scope(self):
        """Test data list policy for user with global scope."""
        input_data = {
            "user": {
                "id": 1,
                "email": "admin@example.com",
                "roles": [
                    {"role": RoleName.CO2_SUPERADMIN.value, "on": {"kind": "global"}}
                ],
            },
            "resource_type": "headcount",
            "action": "list",
        }

        result = await query_policy("authz/data/list", input_data)

        assert result["allow"] is True
        assert result["filters"]["scope"] == "global"
        assert "unit_ids" not in result["filters"]

    @pytest.mark.asyncio
    async def test_query_policy_data_list_unit_scope(self):
        """Test data list policy for user with unit scope."""
        input_data = {
            "user": {
                "id": 2,
                "email": "principal@example.com",
                "roles": [
                    {
                        "role": RoleName.CO2_USER_PRINCIPAL.value,
                        "on": {"kind": "unit", "institutional_id": "123"},
                    }
                ],
            },
            "resource_type": "equipment",
            "action": "list",
        }

        result = await query_policy("authz/data/list", input_data)

        assert result["allow"] is True
        assert result["filters"]["scope"] == "unit"
        assert "123" in result["filters"]["unit_ids"]

    @pytest.mark.asyncio
    async def test_query_policy_data_list_own_scope(self):
        """Test data list policy for standard user (own scope)."""
        input_data = {
            "user": {
                "id": 3,
                "email": "standard@example.com",
                "roles": [],
            },
            "resource_type": "professional_travel",
            "action": "list",
        }

        result = await query_policy("authz/data/list", input_data)

        assert result["allow"] is True
        assert result["filters"]["scope"] == "own"
        assert result["filters"]["user_id"] == 3

    @pytest.mark.asyncio
    async def test_query_policy_data_list_missing_user(self):
        """Test data list policy with missing user."""
        input_data = {
            "resource_type": "headcount",
            "action": "list",
        }

        result = await query_policy("authz/data/list", input_data)

        assert result["allow"] is False
        assert "Missing user" in result["reason"]


class TestQueryPolicyResourceAccess:
    """Tests for query_policy with resource access policy."""

    @pytest.mark.asyncio
    async def test_query_policy_resource_access_professional_travel_denied_by_default(
        self,
    ):
        """professional_travel's bespoke rule (API read-only, unit/owner
        allow) was retired for #951 — the imported-branch lock in
        app.core.data_entry_permissions supersedes it. It now falls through
        to the same deny-by-default as any other unhandled resource_type,
        even for an owner/global-scope caller who'd have been allowed
        before.
        """
        input_data = {
            "user": {
                "id": 123,
                "email": "user@example.com",
                "roles": [
                    {"role": RoleName.CO2_SUPERADMIN.value, "on": {"kind": "global"}}
                ],
            },
            "resource_type": "professional_travel",
            "resource": {
                "id": 100,
                "provider": "manual",
                "created_by": 123,
                "unit_id": "456",
            },
        }

        result = await query_policy("authz/resource/access", input_data)

        assert result["allow"] is False
        assert "No policy defined" in result["reason"]

    @pytest.mark.asyncio
    async def test_query_policy_resource_access_missing_resource(self):
        """Test resource access with missing resource."""
        input_data = {
            "user": {
                "id": 1,
                "email": "user@example.com",
                "roles": [],
            },
            "resource_type": "professional_travel",
        }

        result = await query_policy("authz/resource/access", input_data)

        assert result["allow"] is False
        assert "Missing resource" in result["reason"]

    @pytest.mark.asyncio
    async def test_query_policy_unknown_resource_type(self):
        """Test resource access with unknown resource type."""
        input_data = {
            "user": {
                "id": 1,
                "email": "user@example.com",
                "roles": [],
            },
            "resource_type": "unknown_type",
            "resource": {"id": 1},
        }

        result = await query_policy("authz/resource/access", input_data)

        assert result["allow"] is False
        assert "No policy defined" in result["reason"]


class TestQueryPolicyUnknownName:
    """An unknown policy name fails closed instead of falling back to allow."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("policy_name", ["authz/unit/list", "unit:query", ""])
    async def test_query_policy_raises_on_an_unknown_name(self, policy_name):
        with pytest.raises(ValueError, match="Unknown policy"):
            await query_policy(policy_name, {"filters": {"unit_ids": ["123"]}})


class TestPlanPolicy:
    """Simulator Plan scoping: shared plans are editable by unit members,
    deletion stays creator-only; breadth comes from ``planner.plans``.
    """

    @staticmethod
    def _policy(user_id: int, role: RoleName | None, unit=None) -> PlanPolicy:
        return PlanPolicy.from_unit(
            _plan_user(user_id, role), unit if unit is not None else _plan_unit()
        )

    def test_creator_can_view_edit_and_delete(self):
        policy = self._policy(1, RoleName.CO2_USER_STD)
        plan = _plan(created_by=1)
        policy.require(plan, "view")
        policy.require(plan, "edit")
        policy.require(plan, "delete")
        assert policy.can_delete(plan)

    def test_unshared_plan_is_invisible_to_other_members(self):
        policy = self._policy(2, RoleName.CO2_USER_PRINCIPAL)
        with pytest.raises(HTTPException) as exc:
            policy.require(_plan(created_by=1), "view")
        assert exc.value.status_code == 404

    @pytest.mark.parametrize(
        "role", [RoleName.CO2_USER_STD, RoleName.CO2_USER_PRINCIPAL]
    )
    def test_shared_plan_is_editable_but_not_deletable_by_other_members(self, role):
        policy = self._policy(2, role)
        plan = _plan(created_by=1, shared=True)
        policy.require(plan, "view")
        policy.require(plan, "edit")
        assert not policy.can_delete(plan)
        with pytest.raises(HTTPException) as exc:
            policy.require(plan, "delete")
        assert exc.value.status_code == 403

    def test_global_scope_bypasses_plan_scoping(self):
        policy = self._policy(99, RoleName.CO2_SUPERADMIN)
        plan = _plan(created_by=1)
        policy.require(plan, "view")
        policy.require(plan, "delete")

    def test_member_of_another_unit_is_denied(self):
        with pytest.raises(HTTPException) as exc:
            self._policy(1, RoleName.CO2_USER_STD, unit=_plan_unit("9999"))
        assert exc.value.status_code == 403

    def test_no_roles_is_denied(self):
        with pytest.raises(HTTPException) as exc:
            self._policy(1, None)
        assert exc.value.status_code == 403

    def test_missing_unit_is_404(self):
        with pytest.raises(HTTPException) as exc:
            PlanPolicy.from_unit(_plan_user(1, RoleName.CO2_USER_STD), None)
        assert exc.value.status_code == 404

    def test_visible_filters_by_view_rule(self):
        policy = self._policy(2, RoleName.CO2_USER_STD)
        own, shared, private = (
            _plan(created_by=2),
            _plan(created_by=1, shared=True),
            _plan(created_by=1),
        )
        assert policy.visible([own, shared, private]) == [own, shared]


class TestRequirePlanScopeForReport:
    """The report-level plan-scope enforcer used by every report-addressed write."""

    @staticmethod
    def _report(project_id):
        report = MagicMock()
        report.carbon_project_id = project_id
        report.unit_id = 1
        return report

    @staticmethod
    def _db(project):
        async def _get(model, key):
            return project if model is CarbonProject else _plan_unit()

        db = MagicMock()
        db.get = AsyncMock(side_effect=_get)
        return db

    @pytest.mark.asyncio
    async def test_noop_when_report_has_no_project(self):
        db = MagicMock()
        db.get = AsyncMock()
        await require_plan_scope_for_report(db, MagicMock(), self._report(None), "edit")
        db.get.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_noop_for_calculator_report(self):
        project = MagicMock()
        project.carbon_report_type = CarbonReportType.CALCULATOR
        # Would raise if plan scoping ran; a Calculator report must pass through.
        await require_plan_scope_for_report(
            self._db(project), _plan_user(2, None), self._report(5), "edit"
        )

    @pytest.mark.asyncio
    async def test_enforces_plan_access_for_plan_report(self):
        project = MagicMock()
        project.carbon_report_type = CarbonReportType.SIMULATOR_PLAN
        project.created_by = 1
        project.is_viewable_by_unit_members = True
        non_creator = _plan_user(2, RoleName.CO2_USER_STD)
        await require_plan_scope_for_report(
            self._db(project), non_creator, self._report(5), "edit"
        )

        project.is_viewable_by_unit_members = False
        with pytest.raises(HTTPException) as exc:
            await require_plan_scope_for_report(
                self._db(project), non_creator, self._report(5), "edit"
            )
        assert exc.value.status_code == 404


class TestCheckModulePermissionForReport:
    """Explore and plan reports (grant and plan years alike) drop the module
    gate to unit membership (#1988, #1983, #2120); Calculator reports
    delegate to the strict per-module gate.
    """

    @staticmethod
    def _report(project_id=5, unit_id=1, is_grant=False):
        report = MagicMock()
        report.carbon_project_id = project_id
        report.unit_id = unit_id
        report.is_grant = is_grant
        return report

    @staticmethod
    def _db(project_type, unit, created_by=2):
        from app.models.carbon_project import CarbonProject

        project = MagicMock()
        project.carbon_report_type = project_type
        project.created_by = created_by

        async def _get(model, key):
            if model is CarbonProject:
                return project
            return unit

        db = MagicMock()
        db.get = AsyncMock(side_effect=_get)
        return db

    @staticmethod
    def _std_user(iid, user_id=2):
        user = MagicMock()
        user.id = user_id
        user.roles = [
            Role(role=RoleName.CO2_USER_STD, on=OwnScope(institutional_id=iid))
        ]
        return user

    @staticmethod
    def _unit(iid="0184"):
        unit = MagicMock()
        unit.institutional_id = iid
        return unit

    @pytest.mark.asyncio
    async def test_explore_report_passes_for_std_unit_member(self):
        from app.models.carbon_report import CarbonReportType

        unit = self._unit("0184")
        result = await check_module_permission_for_report(
            current_user=self._std_user("0184"),
            module_id="headcount",
            action="view",
            db=self._db(CarbonReportType.SIMULATOR_EXPLORE, unit),
            report=self._report(),
        )
        assert result is unit

    @pytest.mark.asyncio
    async def test_plan_year_report_passes_for_std_unit_member(self):
        from app.models.carbon_report import CarbonReportType

        unit = self._unit("0184")
        with patch(
            "app.core.policy.check_module_permission_for_unit",
            AsyncMock(),
        ) as delegate:
            result = await check_module_permission_for_report(
                current_user=self._std_user("0184"),
                module_id="equipment",
                action="edit",
                db=self._db(CarbonReportType.SIMULATOR_PLAN, unit),
                report=self._report(is_grant=False),
            )
        assert result is unit
        delegate.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_plan_year_report_denies_std_of_other_unit(self):
        from app.models.carbon_report import CarbonReportType

        with pytest.raises(HTTPException) as exc:
            await check_module_permission_for_report(
                current_user=self._std_user("9999"),
                module_id="equipment",
                action="edit",
                db=self._db(CarbonReportType.SIMULATOR_PLAN, self._unit("0184")),
                report=self._report(is_grant=False),
            )
        assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_grant_plan_report_passes_for_std_unit_member(self):
        from app.models.carbon_report import CarbonReportType

        unit = self._unit("0184")
        result = await check_module_permission_for_report(
            current_user=self._std_user("0184"),
            module_id="equipment",
            action="edit",
            db=self._db(CarbonReportType.SIMULATOR_PLAN, unit),
            report=self._report(is_grant=True),
        )
        assert result is unit

    @pytest.mark.asyncio
    async def test_grant_plan_report_denies_std_of_other_unit(self):
        from app.models.carbon_report import CarbonReportType

        with pytest.raises(HTTPException) as exc:
            await check_module_permission_for_report(
                current_user=self._std_user("9999"),
                module_id="equipment",
                action="edit",
                db=self._db(CarbonReportType.SIMULATOR_PLAN, self._unit("0184")),
                report=self._report(is_grant=True),
            )
        assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_explore_report_denies_std_of_other_unit(self):
        from app.models.carbon_report import CarbonReportType

        with pytest.raises(HTTPException) as exc:
            await check_module_permission_for_report(
                current_user=self._std_user("9999"),
                module_id="headcount",
                action="view",
                db=self._db(CarbonReportType.SIMULATOR_EXPLORE, self._unit("0184")),
                report=self._report(),
            )
        assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_simulator_report_missing_unit_is_404(self):
        from app.models.carbon_report import CarbonReportType

        with pytest.raises(HTTPException) as exc:
            await check_module_permission_for_report(
                current_user=self._std_user("0184"),
                module_id="headcount",
                action="view",
                db=self._db(CarbonReportType.SIMULATOR_EXPLORE, None),
                report=self._report(),
            )
        assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_calculator_report_delegates_to_unit_gate(self):
        from app.models.carbon_report import CarbonReportType

        unit = self._unit("0184")
        user = self._std_user("0184")
        db = self._db(CarbonReportType.CALCULATOR, unit)
        with patch(
            "app.core.policy.check_module_permission_for_unit",
            AsyncMock(return_value=unit),
        ) as delegate:
            result = await check_module_permission_for_report(
                current_user=user,
                module_id="headcount",
                action="view",
                db=db,
                report=self._report(unit_id=7),
            )
        assert result is unit
        delegate.assert_awaited_once_with(
            current_user=user,
            module_id="headcount",
            action="view",
            db=db,
            unit_id=7,
        )

    @pytest.mark.asyncio
    async def test_report_without_project_delegates_to_unit_gate(self):
        unit = self._unit("0184")
        user = self._std_user("0184")
        db = MagicMock()
        db.get = AsyncMock()
        with patch(
            "app.core.policy.check_module_permission_for_unit",
            AsyncMock(return_value=unit),
        ) as delegate:
            result = await check_module_permission_for_report(
                current_user=user,
                module_id="headcount",
                action="view",
                db=db,
                report=self._report(project_id=None, unit_id=7),
            )
        assert result is unit
        db.get.assert_not_awaited()
        delegate.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_explore_report_denies_non_creator_same_unit(self):
        """#2461: unit membership alone must not open a colleague's sandbox."""
        from app.models.carbon_report import CarbonReportType

        unit = self._unit("0184")
        other_user = self._std_user("0184", user_id=99)
        with pytest.raises(HTTPException) as exc:
            await check_module_permission_for_report(
                current_user=other_user,
                module_id="headcount",
                action="edit",
                db=self._db(CarbonReportType.SIMULATOR_EXPLORE, unit, created_by=1),
                report=self._report(),
            )
        assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_plan_report_ignores_creator_mismatch(self):
        """Plan sharing stays governed by require_plan_scope_for_report, not
        created_by — #2461 must not regress Plan's existing sharing model.
        """
        from app.models.carbon_report import CarbonReportType

        unit = self._unit("0184")
        other_user = self._std_user("0184", user_id=99)
        result = await check_module_permission_for_report(
            current_user=other_user,
            module_id="equipment",
            action="edit",
            db=self._db(CarbonReportType.SIMULATOR_PLAN, unit, created_by=1),
            report=self._report(is_grant=False),
        )
        assert result is unit


class TestRequireExploreOwnership:
    """Direct tests for the #2461 Explore ownership gate."""

    def _project(self, report_type, created_by):
        project = MagicMock()
        project.carbon_report_type = report_type
        project.created_by = created_by
        return project

    def test_noop_for_none_project(self):
        require_explore_ownership(MagicMock(id=1), None)

    def test_noop_for_non_explore_project(self):
        project = self._project(CarbonReportType.SIMULATOR_PLAN, created_by=1)
        require_explore_ownership(MagicMock(id=2), project)

    def test_noop_for_owner(self):
        project = self._project(CarbonReportType.SIMULATOR_EXPLORE, created_by=1)
        require_explore_ownership(MagicMock(id=1), project)

    def test_denies_non_owner(self):
        project = self._project(CarbonReportType.SIMULATOR_EXPLORE, created_by=1)
        with pytest.raises(HTTPException) as exc:
            require_explore_ownership(MagicMock(id=2), project)
        assert exc.value.status_code == 404
        assert exc.value.detail == "Carbon report not found"


class TestReportOfAToolThatIsOff:
    """Both report gates refuse a report whose tool is off (#3429)."""

    CASES = [
        (CarbonReportType.CALCULATOR, "TOOL_CALCULATOR_ENABLED"),
        (CarbonReportType.SIMULATOR_EXPLORE, "TOOL_EXPLORER_ENABLED"),
        (CarbonReportType.SIMULATOR_PLAN, "TOOL_PLANNER_ENABLED"),
    ]

    @staticmethod
    def _report():
        report = MagicMock()
        report.carbon_project_id = 5
        report.unit_id = 1
        return report

    @staticmethod
    def _db(project_type):
        project = MagicMock()
        project.carbon_report_type = project_type
        project.created_by = 2
        project.is_viewable_by_unit_members = True

        async def _get(model, key):
            return project if model is CarbonProject else _plan_unit()

        db = MagicMock()
        db.get = AsyncMock(side_effect=_get)
        return db

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("project_type", "setting"), CASES)
    async def test_plan_scope_gate_answers_404(
        self, monkeypatch, project_type, setting
    ):
        monkeypatch.setattr(get_settings(), setting, False)

        with pytest.raises(HTTPException) as exc:
            await require_plan_scope_for_report(
                self._db(project_type), _plan_user(2, None), self._report(), "view"
            )
        assert exc.value.status_code == 404

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("project_type", "setting"), CASES)
    async def test_module_gate_answers_404(self, monkeypatch, project_type, setting):
        monkeypatch.setattr(get_settings(), setting, False)

        with pytest.raises(HTTPException) as exc:
            await check_module_permission_for_report(
                current_user=_plan_user(2, None),
                module_id="headcount",
                action="view",
                db=self._db(project_type),
                report=self._report(),
            )
        assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_report_without_project_follows_the_calculator(self, monkeypatch):
        monkeypatch.setattr(get_settings(), "TOOL_CALCULATOR_ENABLED", False)
        report = self._report()
        report.carbon_project_id = None

        with pytest.raises(HTTPException) as exc:
            await require_plan_scope_for_report(
                MagicMock(), _plan_user(2, None), report, "view"
            )
        assert exc.value.status_code == 404
