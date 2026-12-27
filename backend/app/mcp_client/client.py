"""Authenticated MCP client over the official SDK's Streamable HTTP transport."""
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable
from urllib.parse import urlsplit

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import Settings

ALLOWED_TOOLS = frozenset({
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
    "place_order", "track_order", "cancel_order",
})


class MCPClientError(Exception):
    def __init__(self, code: str, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class MCPToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class MCPToolResult:
    name: str
    data: Any = None
    text: str = ""
    is_error: bool = False


def resolve_mcp_endpoint(settings: Settings, render_external_url: str | None = None) -> str:
    """Accept only a configured MCP endpoint or Render's own external origin."""
    value = settings.mcp_base_url.strip() or (render_external_url or "").strip()
    if not value:
        raise MCPClientError("mcp_not_configured", "Set MCP_BASE_URL to the app's /mcp endpoint.")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        raise MCPClientError("mcp_not_configured", "MCP_BASE_URL must be an http(s) endpoint without credentials.")
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"} and parsed.scheme != "https":
        raise MCPClientError("mcp_not_configured", "Remote MCP endpoints must use HTTPS.")
    if parsed.query or parsed.fragment:
        raise MCPClientError("mcp_not_configured", "MCP_BASE_URL must not include a query or fragment.")
    path = parsed.path.rstrip("/")
    if path in {"", "/"}:
        path = "/mcp"
    if path != "/mcp":
        raise MCPClientError("mcp_not_configured", "MCP_BASE_URL must point exactly to /mcp.")
    if render_external_url:
        render = urlsplit(render_external_url.strip())
        if (render.scheme != "https" or not render.hostname
                or (render.hostname, render.port) != (parsed.hostname, parsed.port)):
            raise MCPClientError("mcp_not_configured", "MCP_BASE_URL must use this Render service's origin.")
    return parsed._replace(path=path).geturl()


class MCPClient:
    def __init__(self, settings: Settings, *, endpoint: str | None = None,
                 http_client_factory: Callable[..., Any] | None = None):
        self.settings = settings
        self.endpoint = endpoint or resolve_mcp_endpoint(settings)
        self.http_client_factory = http_client_factory

    @asynccontextmanager
    async def _session(self, token: str) -> AsyncIterator[ClientSession]:
        if not token:
            raise MCPClientError("mcp_auth", "A user access token is required for MCP calls.")
        timeout = httpx2.Timeout(20.0, connect=5.0, read=20.0, write=10.0, pool=5.0)
        if self.http_client_factory:
            http_client = self.http_client_factory(headers={"Authorization": f"Bearer {token}"},
                                                    timeout=timeout)
        else:
            http_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
        try:
            async with http_client:
                async with streamable_http_client(
                    self.endpoint, http_client=http_client, terminate_on_close=True
                ) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        yield session
        except httpx2.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 401:
                raise MCPClientError("mcp_auth", "The MCP server rejected the current user token.",
                                     status_code=401) from exc
            raise MCPClientError("mcp_http", "The MCP server returned an HTTP error.",
                                 status_code=status) from exc
        except (httpx2.TimeoutException, TimeoutError) as exc:
            raise MCPClientError("mcp_timeout", "The MCP server did not respond in time.") from exc
        except httpx2.RequestError as exc:
            raise MCPClientError("mcp_unavailable", "The MCP server could not be reached.") from exc
        except MCPClientError:
            raise
        except Exception as exc:
            raise MCPClientError("mcp_protocol", "The MCP server returned an invalid response.") from exc

    async def list_tools(self, token: str) -> list[MCPToolSpec]:
        async with self._session(token) as session:
            result = await session.list_tools()
        found: dict[str, MCPToolSpec] = {}
        for item in result.tools:
            name = getattr(item, "name", "")
            if name not in ALLOWED_TOOLS:
                continue
            schema = getattr(item, "inputSchema", None) or getattr(item, "input_schema", None) or {}
            if not isinstance(schema, dict):
                raise MCPClientError("mcp_schema", "The MCP server returned an invalid tool schema.")
            found[name] = MCPToolSpec(name, getattr(item, "description", "") or "", schema)
        missing = ALLOWED_TOOLS - found.keys()
        if missing:
            raise MCPClientError("mcp_tools_missing", "The MCP server is missing required commerce tools.")
        return [found[name] for name in sorted(found)]

    async def call_tool(self, token: str, name: str, arguments: dict[str, Any]) -> MCPToolResult:
        if name not in ALLOWED_TOOLS:
            raise MCPClientError("tool_not_allowed", "That tool is not available to Genie.")
        async with self._session(token) as session:
            result = await session.call_tool(name, arguments)
        structured = getattr(result, "structuredContent", None)
        if structured is None:
            structured = getattr(result, "structured_content", None)
        text_parts = [getattr(block, "text", "") for block in (getattr(result, "content", None) or [])
                      if getattr(block, "text", None)]
        text = "\n".join(text_parts)
        is_error = bool(getattr(result, "isError", False) or getattr(result, "is_error", False))
        data = structured
        if data is None and text:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = None
        return MCPToolResult(name=name, data=data, text=text, is_error=is_error)
