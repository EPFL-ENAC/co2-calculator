"""Tool visibility settings and gates (#3429)."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.config import Settings, get_settings
from app.core.tools import (
    Tool,
    assert_tool_settings,
    enabled_tools,
    require_report_tool,
    require_tool,
)
from app.models.carbon_report import CarbonReportType

SETTING_BY_TOOL = {
    Tool.CALCULATOR: "TOOL_CALCULATOR_ENABLED",
    Tool.EXPLORER: "TOOL_EXPLORER_ENABLED",
    Tool.PLANNER: "TOOL_PLANNER_ENABLED",
}


def _project(report_type: CarbonReportType) -> SimpleNamespace:
    return SimpleNamespace(carbon_report_type=report_type)


@pytest.mark.parametrize("setting", SETTING_BY_TOOL.values())
def test_every_tool_is_on_by_default(setting):
    assert Settings.model_fields[setting].default is True


@pytest.mark.parametrize("tool", list(Tool))
def test_require_tool_answers_404_when_the_tool_is_off(monkeypatch, tool):
    require_tool(tool)

    monkeypatch.setattr(get_settings(), SETTING_BY_TOOL[tool], False)

    with pytest.raises(HTTPException) as exc:
        require_tool(tool)
    assert exc.value.status_code == 404
    assert tool not in enabled_tools()


@pytest.mark.parametrize(
    ("report_type", "tool"),
    [
        (CarbonReportType.CALCULATOR, Tool.CALCULATOR),
        (CarbonReportType.SIMULATOR_EXPLORE, Tool.EXPLORER),
        (CarbonReportType.SIMULATOR_PLAN, Tool.PLANNER),
    ],
)
def test_a_report_follows_the_tool_of_its_project(monkeypatch, report_type, tool):
    monkeypatch.setattr(get_settings(), SETTING_BY_TOOL[tool], False)

    with pytest.raises(HTTPException) as exc:
        require_report_tool(_project(report_type))
    assert exc.value.status_code == 404

    for other_type in CarbonReportType:
        if other_type != report_type:
            require_report_tool(_project(other_type))


def test_a_report_without_project_is_gated_as_the_calculator(monkeypatch):
    require_report_tool(None)

    monkeypatch.setattr(get_settings(), "TOOL_CALCULATOR_ENABLED", False)

    with pytest.raises(HTTPException) as exc:
        require_report_tool(None)
    assert exc.value.status_code == 404


def test_boot_refuses_every_tool_off(monkeypatch):
    assert_tool_settings()

    for setting in SETTING_BY_TOOL.values():
        monkeypatch.setattr(get_settings(), setting, False)

    with pytest.raises(RuntimeError, match="at least one tool"):
        assert_tool_settings()
