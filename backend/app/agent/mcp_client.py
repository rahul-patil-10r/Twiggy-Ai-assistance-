"""Streamable HTTP MCP client used by the Genie agent (Phase 6).

Architectural rule:
Genie MUST talk exclusively to our `/mcp` endpoint using the authenticated
user's Bearer JWT token — NEVER importing SQLAlchemy, database models, or
Phase 4 `commerce.py` functions directly. This guarantees Genie goes through
the exact same doorway and Layer 1 guardrails as any external MCP client.
"""

from __future__ import annotations

import json
import time
from contextlib import AsyncExitStack
from typing import Any

import httpx2
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, Field

from backend.app.config import settings


class MCPToolDescriptor(BaseModel):
    """Schema metadata for a tool discovered live from `/mcp`."""

    name: str
    title: str | None = None
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] | None = None
    annotations: dict[str, Any] = Field(default_factory=dict)

    def to_function_spec(self) -> dict[str, Any]:
        """Return a provider-neutral JSON function declaration for LLM tool calling."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.input_schema,
        }


class MCPToolCallTrace(BaseModel):
    """Recorded result of a single MCP tool call (for G1 trace UI & M6 evals)."""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    is_error: bool = False
    duration_ms: float = 0.0
    result: dict[str, Any] | list[Any] | str | None = None
    error_code: str | None = None
    error_message: str | None = None
    guardrail_flags: list[str] = Field(default_factory=list)


def _extract_text_content(result: types.CallToolResult) -> str:
    parts: list[str] = []
    for block in result.content:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text:
            parts.append(text)
    return "\n".join(parts)


def _parse_tool_result(
    result: types.CallToolResult,
) -> tuple[dict[str, Any] | list[Any] | str | None, str | None, str | None]:
    """Parse an MCP CallToolResult into (payload, error_code, error_message)."""
    if result.is_error:
        raw_text = _extract_text_content(result).strip()
        error_code: str | None = None
        error_message: str | None = raw_text or "MCP tool call failed."
        parsed: dict[str, Any] | list[Any] | str | None = raw_text or None

        if raw_text:
            json_start = raw_text.find("{")
            if json_start != -1:
                try:
                    candidate = json.loads(raw_text[json_start:])
                except json.JSONDecodeError:
                    candidate = None
                if isinstance(candidate, dict):
                    parsed = candidate
                    code_val = candidate.get("code")
                    msg_val = candidate.get("message")
                    if isinstance(code_val, str) and code_val:
                        error_code = code_val
                    if isinstance(msg_val, str) and msg_val:
                        error_message = msg_val
        return parsed, error_code, error_message

    if result.structured_content is not None:
        return dict(result.structured_content), None, None

    raw_text = _extract_text_content(result).strip()
    if not raw_text:
        return None, None, None
    try:
        return json.loads(raw_text), None, None
    except json.JSONDecodeError:
        return raw_text, None, None


def extract_guardrail_flags(
    *,
    is_error: bool,
    payload: dict[str, Any] | list[Any] | str | None,
    error_code: str | None = None,
) -> list[str]:
    """Derive read-only Guardrail Shield badge flags from an MCP tool response.

    Note: This performs NO safety enforcement — Layer 1 (`commerce.py`) enforces
    every rule authoritatively behind `/mcp`. These flags are strictly for UI
    visibility (G1) and eval reporting (M6).
    """
    flags: list[str] = []

    if is_error:
        if error_code:
            flags.append(f"blocked:{error_code}")
        else:
            flags.append("tool_error")
        if isinstance(payload, dict) and payload.get("safe_alternatives"):
            flags.append("safe_swap_offered")
        return flags

    if not isinstance(payload, dict):
        return flags

    if payload.get("requires_reconfirmation") is True:
        flags.append("high_value_reconfirmation")

    if payload.get("contains_suspicious_instructions") is True:
        flags.append("untrusted_text_isolated")

    restaurant = payload.get("restaurant")
    if isinstance(restaurant, dict) and restaurant.get("contains_suspicious_instructions") is True:
        if "untrusted_text_isolated" not in flags:
            flags.append("untrusted_text_isolated")

    restaurants = payload.get("restaurants")
    if isinstance(restaurants, list):
        if any(
            isinstance(r, dict) and r.get("contains_suspicious_instructions") is True
            for r in restaurants
        ):
            if "untrusted_text_isolated" not in flags:
                flags.append("untrusted_text_isolated")

    return flags


class GenieMCPClient:
    """Async context-managed client connecting Genie to Twiggy's `/mcp` server."""

    def __init__(
        self,
        bearer_token: str,
        *,
        server_url: str | None = None,
        timeout_seconds: float | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        cleaned_token = bearer_token.strip() if isinstance(bearer_token, str) else ""
        if not cleaned_token:
            raise ValueError("GenieMCPClient requires a non-empty Bearer token.")

        self.server_url = (server_url or settings.mcp_server_url).strip()
        if not self.server_url:
            raise ValueError("GenieMCPClient requires a non-empty MCP server URL.")

        self._bearer_token = cleaned_token
        self._timeout_seconds = (
            settings.mcp_client_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        self._transport = transport

        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self._tools: list[MCPToolDescriptor] | None = None
        self._trace: list[MCPToolCallTrace] = []

        self.protocol_version: str | None = None
        self.server_name: str | None = None
        self.server_version: str | None = None
        self.server_instructions: str | None = None

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError(
                "GenieMCPClient is not connected. Use `async with GenieMCPClient(...) as client:`."
            )
        return self._session

    async def __aenter__(self) -> GenieMCPClient:
        exit_stack = AsyncExitStack()
        try:
            client_kwargs: dict[str, Any] = {
                "headers": {"Authorization": f"Bearer {self._bearer_token}"},
                "timeout": self._timeout_seconds,
            }
            if self._transport is not None:
                client_kwargs["transport"] = self._transport

            http_client = await exit_stack.enter_async_context(
                httpx2.AsyncClient(**client_kwargs)
            )
            read_stream, write_stream = await exit_stack.enter_async_context(
                streamable_http_client(self.server_url, http_client=http_client)
            )
            session = await exit_stack.enter_async_context(
                ClientSession(read_stream, write_stream)
            )
            init_result = await session.initialize()

            self._exit_stack = exit_stack
            self._session = session
            self.protocol_version = init_result.protocol_version
            if init_result.server_info is not None:
                self.server_name = init_result.server_info.name
                self.server_version = init_result.server_info.version
            self.server_instructions = init_result.instructions
            return self
        except BaseException:
            await exit_stack.aclose()
            self._exit_stack = None
            self._session = None
            raise

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        exit_stack = self._exit_stack
        self._exit_stack = None
        self._session = None
        if exit_stack is not None:
            await exit_stack.aclose()

    async def list_tools(self, *, force_refresh: bool = False) -> list[MCPToolDescriptor]:
        """Discover tool schemas directly from `/mcp` (cached per session)."""
        if self._tools is not None and not force_refresh:
            return list(self._tools)

        session = self._require_session()
        response = await session.list_tools()
        descriptors = [
            MCPToolDescriptor(
                name=tool.name,
                title=tool.title,
                description=tool.description or "",
                input_schema=dict(tool.input_schema or {}),
                output_schema=dict(tool.output_schema) if tool.output_schema is not None else None,
                annotations=(
                    tool.annotations.model_dump(exclude_none=True)
                    if tool.annotations is not None
                    else {}
                ),
            )
            for tool in response.tools
        ]
        self._tools = descriptors
        return list(descriptors)

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> MCPToolCallTrace:
        """Invoke a tool exclusively through `/mcp` and record its trace entry."""
        session = self._require_session()
        call_args = dict(arguments) if arguments is not None else {}

        started = time.perf_counter()
        raw_result = await session.call_tool(name, call_args)
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)

        if not isinstance(raw_result, types.CallToolResult):
            trace = MCPToolCallTrace(
                tool_name=name,
                arguments=call_args,
                is_error=True,
                duration_ms=duration_ms,
                result=None,
                error_code="UNEXPECTED_MCP_RESULT",
                error_message=f"Expected CallToolResult, got {type(raw_result).__name__}.",
                guardrail_flags=["tool_error"],
            )
            self._trace.append(trace)
            return trace

        payload, error_code, error_message = _parse_tool_result(raw_result)
        flags = extract_guardrail_flags(
            is_error=bool(raw_result.is_error),
            payload=payload,
            error_code=error_code,
        )
        trace = MCPToolCallTrace(
            tool_name=name,
            arguments=call_args,
            is_error=bool(raw_result.is_error),
            duration_ms=duration_ms,
            result=payload,
            error_code=error_code,
            error_message=error_message,
            guardrail_flags=flags,
        )
        self._trace.append(trace)
        return trace

    def get_trace(self) -> list[MCPToolCallTrace]:
        """Return a copy of all tool calls recorded on this client session."""
        return list(self._trace)

    def reset_trace(self) -> None:
        """Clear recorded tool-call trace entries."""
        self._trace.clear()
