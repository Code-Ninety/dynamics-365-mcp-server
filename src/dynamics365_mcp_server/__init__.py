"""Governed Model Context Protocol server for Microsoft Dynamics 365 Business Central."""

from dynamics365_mcp_server.config import Settings
from dynamics365_mcp_server.exceptions import (
    D365AuthError,
    D365GovernanceError,
    D365MCPError,
    D365ODataError,
    D365ValidationError,
)

__all__ = [
    "D365AuthError",
    "D365GovernanceError",
    "D365MCPError",
    "D365ODataError",
    "D365ValidationError",
    "Settings",
    "__version__",
]

__version__ = "1.0.0"
