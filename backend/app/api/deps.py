"""API dependencies for dependency injection."""

from collections.abc import Callable

from fastapi import Depends

from app.core.security import (
    check_permission,
    get_current_user,
    is_permitted,
)
from app.core.tools import Tool, require_tool
from app.db import get_db
from app.models.user import User

# Re-export commonly used dependencies
__all__ = [
    "get_db",
    "get_current_user",
    "is_permitted",
    "check_permission",
    "tool_enabled",
]


def tool_enabled(tool: Tool) -> Callable[..., None]:
    """Dependency for a route, or a router, that belongs to one tool (#3429).

    It resolves the session user first, so an anonymous caller gets 401 and
    does not learn which tools the deployment serves.
    """

    def dependency(_user: User = Depends(get_current_user)) -> None:
        require_tool(tool)

    return dependency
