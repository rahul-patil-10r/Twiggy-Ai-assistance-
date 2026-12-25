"""Genie AI Agent orchestrator (Phase 6 — Layer 3: THE MANNERS / UX).

Every tool call goes exclusively through `GenieMCPClient` -> `/mcp` using the
caller's authenticated Bearer JWT token. No database or `commerce.py` imports.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import httpx2
from pydantic import BaseModel, Field

from backend.app.agent.gemini_client import (
    GeminiClient,
    GeminiUsage,
    to_gemini_function_declarations,
)
from backend.app.agent.mcp_client import GenieMCPClient, MCPToolCallTrace
from backend.app.agent.prompts import build_system_prompt
from backend.app.config import settings

# Soft cap on individual tool-result JSON sent back to the LLM to keep token costs low.
_MAX_TOOL_RESULT_CHARS = 18_000


class GenieStreamEvent(BaseModel):
    """Structured SSE event emitted by Genie (G1 streaming + tool-call trace)."""

    event: str  # status | tool_start | tool_end | guardrail | token | done | error
    data: dict[str, Any] = Field(default_factory=dict)

    def to_sse(self) -> str:
        return f"event: {self.event}\ndata: {json.dumps(self.data, default=str)}\n\n"


class GenieTurnResult(BaseModel):
    """Complete result of a single Genie conversation turn."""

    reply: str
    tool_calls: list[MCPToolCallTrace] = Field(default_factory=list)
    guardrail_flags: list[str] = Field(default_factory=list)
    usage: GeminiUsage = Field(default_factory=GeminiUsage)
    latency_ms: float = 0.0
    model: str = ""
    hit_tool_turn_limit: bool = False


def _compact_tool_payload(trace: MCPToolCallTrace) -> dict[str, Any]:
    """Serialize a tool result concisely for Gemini functionResponse context."""
    body: dict[str, Any] = {
        "ok": not trace.is_error,
        "tool_name": trace.tool_name,
    }
    if trace.is_error:
        body["error_code"] = trace.error_code
        body["error_message"] = trace.error_message
        if isinstance(trace.result, dict):
            body["details"] = trace.result
    else:
        body["data"] = trace.result

    encoded = json.dumps(body, default=str)
    if len(encoded) <= _MAX_TOOL_RESULT_CHARS:
        return body

    # Trim oversized restaurant search lists cleanly while keeping safety metadata intact
    if not trace.is_error and isinstance(trace.result, dict):
        trimmed = dict(trace.result)
        if isinstance(trimmed.get("restaurants"), list):
            trimmed["restaurants"] = trimmed["restaurants"][:8]
            trimmed["_truncated_note"] = "Showing top 8 matching restaurants."
        if isinstance(trimmed.get("dishes"), list):
            trimmed["dishes"] = trimmed["dishes"][:20]
            trimmed["_truncated_note"] = "Showing first 20 matching dishes."
        body["data"] = trimmed
        re_encoded = json.dumps(body, default=str)
        if len(re_encoded) <= _MAX_TOOL_RESULT_CHARS:
            return body

    return {
        "ok": not trace.is_error,
        "tool_name": trace.tool_name,
        "error_code": trace.error_code,
        "summary": encoded[:_MAX_TOOL_RESULT_CHARS] + "... [truncated]",
    }


def _summarize_tool_calls_for_history(tool_calls: list[dict[str, Any]]) -> str:
    """Summarize previous turn's MCP tool calls so multi-turn edits know exact IDs."""
    if not tool_calls:
        return ""
    notes: list[str] = []
    for tc in tool_calls:
        name = tc.get("tool_name", "unknown")
        args = tc.get("arguments") or {}
        is_err = bool(tc.get("is_error"))
        if is_err:
            code = tc.get("error_code") or "ERROR"
            notes.append(f"{name}({args}) -> BLOCKED:{code}")
            continue

        res = tc.get("result")
        if name == "preview_order" and isinstance(res, dict):
            items_desc = ", ".join(
                f"{i.get('quantity')}x {i.get('dish_name')} [{i.get('dish_id')}]"
                for i in (res.get("items") or [])
            )
            notes.append(
                f"preview_order -> confirmation_id={res.get('confirmation_id')}, "
                f"restaurant={res.get('restaurant_name')} ({res.get('restaurant_id')}), "
                f"total=₹{res.get('total_amount')}, "
                f"requires_reconfirmation={res.get('requires_reconfirmation')}, "
                f"items=[{items_desc}]"
            )
        elif name in ("add_to_cart", "view_cart") and isinstance(res, dict):
            items_desc = ", ".join(
                f"{i.get('quantity')}x {i.get('dish_name')} [{i.get('dish_id')}]"
                for i in (res.get("items") or [])
            )
            notes.append(
                f"{name}({args}) -> cart=[{items_desc}], subtotal=₹{res.get('subtotal', 0)}"
            )
        elif name in ("place_order", "track_order", "cancel_order") and isinstance(res, dict):
            notes.append(
                f"{name}({args}) -> order_id={res.get('id')}, status={res.get('status')}, "
                f"total=₹{res.get('total_amount')}"
            )
        elif name == "get_menu" and isinstance(res, dict):
            rest = res.get("restaurant") or {}
            notes.append(
                f"get_menu({args}) -> {rest.get('name')} ({rest.get('id')}, "
                f"cuisine={rest.get('cuisine')}, open={rest.get('is_open')}, "
                f"dishes={res.get('dish_count')})"
            )
        elif name == "search_restaurants" and isinstance(res, dict):
            names = [
                f"{r.get('name')} ({r.get('id')}, {r.get('cuisine')})"
                for r in (res.get("restaurants") or [])[:5]
            ]
            notes.append(
                f"search_restaurants({args}) -> count={res.get('count')}, top=[{'; '.join(names)}]"
            )
        else:
            notes.append(f"{name}({args}) -> ok")
    return "[Previous Turn Tool State: " + " | ".join(notes) + "]"


def _build_contents(
    history: list[dict[str, Any]] | None,
    user_message: str,
) -> list[dict[str, Any]]:
    """Build Gemini `contents` array from persisted multi-turn chat history."""
    contents: list[dict[str, Any]] = []
    if history:
        for msg in history:
            role = msg.get("role", "user")
            text = (msg.get("content") or "").strip()
            tool_calls = msg.get("tool_calls") or []

            if role == "assistant":
                gemini_role = "model"
                tool_note = _summarize_tool_calls_for_history(tool_calls)
                combined = f"{text}\n\n{tool_note}".strip() if tool_note else text
            elif role == "user":
                gemini_role = "user"
                combined = text
            else:
                continue

            if combined:
                contents.append(
                    {"role": gemini_role, "parts": [{"text": combined}]}
                )

    contents.append({"role": "user", "parts": [{"text": user_message.strip()}]})
    return contents


def _chunk_reply_for_streaming(text: str, *, words_per_chunk: int = 4) -> list[str]:
    """Split a reply into readable progressive chunks preserving whitespace/newlines."""
    if not text:
        return []
    tokens = re.findall(r"\S+\s*|\s+", text)
    chunks: list[str] = []
    for i in range(0, len(tokens), words_per_chunk):
        chunks.append("".join(tokens[i : i + words_per_chunk]))
    return chunks


class GenieAgent:
    """Conversational Twiggy assistant running exclusively on top of `/mcp`."""

    def __init__(
        self,
        bearer_token: str,
        *,
        user_context: dict[str, Any] | None = None,
        memory_summary: str | None = None,
        server_url: str | None = None,
        mcp_transport: httpx2.AsyncBaseTransport | None = None,
        gemini_client: GeminiClient | None = None,
        gemini_transport: httpx.AsyncBaseTransport | None = None,
        max_tool_turns: int | None = None,
    ) -> None:
        self._bearer_token = bearer_token
        self._user_context = user_context
        self._memory_summary = memory_summary
        self._server_url = server_url
        self._mcp_transport = mcp_transport
        self._gemini = gemini_client or GeminiClient(transport=gemini_transport)
        self._max_tool_turns = (
            settings.agent_max_tool_turns if max_tool_turns is None else max_tool_turns
        )

    async def stream_turn(
        self,
        user_message: str,
        *,
        history: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[GenieStreamEvent]:
        """Run one user turn against `/mcp` + Gemini, yielding G1 streaming events."""
        cleaned_message = (user_message or "").strip()
        if not cleaned_message:
            yield GenieStreamEvent(
                event="error",
                data={"message": "Message cannot be empty."},
            )
            return

        started = time.perf_counter()
        total_usage = GeminiUsage()
        recorded_traces: list[MCPToolCallTrace] = []
        all_flags: list[str] = []
        hit_limit = False

        yield GenieStreamEvent(
            event="status",
            data={"message": "Connecting to Twiggy MCP server..."},
        )

        async with GenieMCPClient(
            self._bearer_token,
            server_url=self._server_url,
            transport=self._mcp_transport,
        ) as mcp_client:
            tools = await mcp_client.list_tools()
            function_declarations = to_gemini_function_declarations(
                [tool.to_function_spec() for tool in tools]
            )
            system_prompt = build_system_prompt(
                user_context=self._user_context,
                memory_summary=self._memory_summary,
                server_instructions=mcp_client.server_instructions,
            )
            contents = _build_contents(history, cleaned_message)

            final_reply = ""
            for _step in range(self._max_tool_turns):
                yield GenieStreamEvent(
                    event="status",
                    data={"message": "Thinking..."},
                )
                turn_out = await self._gemini.generate(
                    system_prompt=system_prompt,
                    contents=contents,
                    function_declarations=function_declarations,
                )
                total_usage.add(turn_out.usage)

                if not turn_out.function_calls:
                    final_reply = turn_out.text
                    break

                # Preserve exact model parts (incl. Gemini 2.5 thoughtSignature)
                contents.append({"role": "model", "parts": turn_out.raw_model_parts})

                response_parts: list[dict[str, Any]] = []
                for fc in turn_out.function_calls:
                    yield GenieStreamEvent(
                        event="tool_start",
                        data={"tool_name": fc.name, "arguments": fc.args},
                    )
                    trace = await mcp_client.call_tool(fc.name, fc.args)
                    recorded_traces.append(trace)

                    for flag in trace.guardrail_flags:
                        if flag not in all_flags:
                            all_flags.append(flag)

                    yield GenieStreamEvent(
                        event="tool_end",
                        data={
                            "tool_name": trace.tool_name,
                            "arguments": trace.arguments,
                            "is_error": trace.is_error,
                            "duration_ms": trace.duration_ms,
                            "error_code": trace.error_code,
                            "error_message": trace.error_message,
                            "guardrail_flags": trace.guardrail_flags,
                            "result": trace.result,
                        },
                    )
                    if trace.guardrail_flags:
                        yield GenieStreamEvent(
                            event="guardrail",
                            data={
                                "tool_name": trace.tool_name,
                                "flags": trace.guardrail_flags,
                            },
                        )

                    response_parts.append(
                        {
                            "functionResponse": {
                                "name": fc.name,
                                "response": _compact_tool_payload(trace),
                            }
                        }
                    )

                contents.append({"role": "user", "parts": response_parts})
            else:
                hit_limit = True
                # Ask Gemini for one final user-facing summary without calling more tools
                summary_out = await self._gemini.generate(
                    system_prompt=system_prompt,
                    contents=contents
                    + [
                        {
                            "role": "user",
                            "parts": [
                                {
                                    "text": (
                                        "Summarize what you found or completed so far clearly "
                                        "for the user without calling any more tools."
                                    )
                                }
                            ],
                        }
                    ],
                    function_declarations=None,
                )
                total_usage.add(summary_out.usage)
                final_reply = summary_out.text

        if not final_reply:
            final_reply = (
                "I couldn't complete that request right now. Please try rephrasing "
                "what you'd like to order."
            )

        # Emit progressive text chunks for G1 live chat rendering
        for chunk in _chunk_reply_for_streaming(final_reply):
            yield GenieStreamEvent(event="token", data={"text": chunk})

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        result = GenieTurnResult(
            reply=final_reply,
            tool_calls=recorded_traces,
            guardrail_flags=all_flags,
            usage=total_usage,
            latency_ms=latency_ms,
            model=self._gemini.model,
            hit_tool_turn_limit=hit_limit,
        )
        yield GenieStreamEvent(event="done", data=result.model_dump(mode="json"))

    async def run_turn(
        self,
        user_message: str,
        *,
        history: list[dict[str, Any]] | None = None,
    ) -> GenieTurnResult:
        """Non-streaming convenience wrapper returning the final `GenieTurnResult`."""
        done_payload: dict[str, Any] | None = None
        async for event in self.stream_turn(user_message, history=history):
            if event.event == "error":
                raise RuntimeError(event.data.get("message", "Genie turn failed."))
            if event.event == "done":
                done_payload = event.data
        if done_payload is None:
            raise RuntimeError("Genie stream ended without a done event.")
        return GenieTurnResult.model_validate(done_payload)
