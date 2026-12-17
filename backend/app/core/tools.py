"""Which tools this deployment serves (#3429).

The Calculator, the Explorer and the Planner are each on or off for a whole
deployment, from the ``TOOL_*_ENABLED`` settings. The backend refuses the
routes of a tool that is off; the frontend reads the list from the
workspace-home payload and hides the rest.

A tool that is off answers 404, not 403: for this deployment the tool does
not exist, and the frontend turns a 403 into a redirect to /unauthorized.
"""

from enum import Enum

from fastapi import HTTPException, status

from app.core.config import get_settings
from app.models.carbon_project import CarbonProject
from app.models.carbon_report import CarbonReportType


class Tool(str, Enum):
    CALCULATOR = "calculator"
    EXPLORER = "explorer"
    PLANNER = "planner"


_SETTING_BY_TOOL = {
    Tool.CALCULATOR: "TOOL_CALCULATOR_ENABLED",
    Tool.EXPLORER: "TOOL_EXPLORER_ENABLED",
    Tool.PLANNER: "TOOL_PLANNER_ENABLED",
}

_TOOL_BY_REPORT_TYPE = {
    CarbonReportType.CALCULATOR: Tool.CALCULATOR,
    CarbonReportType.SIMULATOR_EXPLORE: Tool.EXPLORER,
    CarbonReportType.SIMULATOR_PLAN: Tool.PLANNER,
}


def is_tool_enabled(tool: Tool) -> bool:
    return getattr(get_settings(), _SETTING_BY_TOOL[tool])


def enabled_tools() -> list[Tool]:
    return [tool for tool in Tool if is_tool_enabled(tool)]


def require_tool(tool: Tool) -> None:
    """Raise 404 when ``tool`` is off for this deployment."""
    if not is_tool_enabled(tool):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"The {tool.value} is not available on this deployment",
        )


def require_report_tool(project: CarbonProject | None) -> None:
    """Raise 404 when the tool that owns a report is off.

    ``project`` is the report's project. A report with no project is gated
    as the Calculator, the same way the module permission gate treats it.
    """
    tool = Tool.CALCULATOR
    if project is not None:
        tool = _TOOL_BY_REPORT_TYPE[project.carbon_report_type]
    require_tool(tool)


def assert_tool_settings() -> None:
    """Fail at boot when every tool is off: the app would serve nothing."""
    if not enabled_tools():
        raise RuntimeError(
            "TOOL_CALCULATOR_ENABLED, TOOL_EXPLORER_ENABLED and "
            "TOOL_PLANNER_ENABLED are all false: turn at least one tool on."
        )
