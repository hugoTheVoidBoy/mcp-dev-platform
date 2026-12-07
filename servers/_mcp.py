"""Shared MCP plumbing for department servers: error conversion and transport startup."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings


def call(fn: Callable[..., Any], expected: type[Exception], *args: Any) -> Any:
    """Call domain code; expected errors go back to the model with their message.

    Any other exception is a crash: the SDK logs it and shows the model only a generic error.
    """
    try:
        return fn(*args)
    except expected as e:
        raise ToolError(str(e)) from e


def serve(mcp: MCPServer, default_port: int) -> None:
    """Run over stdio (local clients, Inspector) or streamable HTTP (Docker), from env vars:
    MCP_TRANSPORT, MCP_HOST, MCP_PORT, MCP_ALLOWED_HOSTS.
    """
    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        mcp.run()
        return
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("MCP_PORT", default_port))
    # Bound to 0.0.0.0 (Docker), the SDK turns host checks off, so list allowed hosts
    # explicitly, e.g. MCP_ALLOWED_HOSTS="test-data:*,localhost:*".
    allowed = [h for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h]
    security = (
        TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=allowed)
        if allowed
        else None
    )
    mcp.run("streamable-http", host=host, port=port, transport_security=security)
