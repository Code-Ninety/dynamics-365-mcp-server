"""Microsoft Entra ID authentication providers."""

from dynamics365_mcp_server.auth.entra_oauth import EntraOAuthProvider, TokenCacheEntry

__all__ = ["EntraOAuthProvider", "TokenCacheEntry"]
