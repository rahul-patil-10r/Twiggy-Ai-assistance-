"""Lightweight Gemini REST client for tool-calling turns (no heavy SDK needed).

Features:
- Sanitizes Pydantic/MCP JSON Schemas into Gemini `functionDeclarations` format
  (resolving `$defs`/`$ref` and `anyOf` nullable unions cleanly).
- Preserves raw model response parts verbatim (including Gemini 2.5
  `thoughtSignature`) across multi-step tool-calling loops.
- Tracks token usage and estimated USD cost (Gemini 2.5 Flash public rates).
- Bounded retry with backoff on transient 429 / 503 responses.
"""

from __future__ import annotations

import asyncio
import copy
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field

from backend.app.config import settings

# Estimated public Gemini 2.5 Flash rates (USD per 1M tokens) for M6 eval reporting.
# Update if switching models; clearly labeled as estimated in eval reports.
GEMINI_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.0-flash": (0.10, 0.40),
}

_GEMINI_SCHEMA_DROP_KEYS = {
    "$schema",
    "$id",
    "$defs",
    "definitions",
    "additionalProperties",
    "default",
    "title",
    "examples",
    "pattern",
    "exclusiveMinimum",
    "exclusiveMaximum",
}


class GeminiError(RuntimeError):
    """Raised when the Gemini API returns a non-recoverable error."""


class GeminiFunctionCall(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class GeminiUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0

    def add(self, other: GeminiUsage) -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens
        self.estimated_cost_usd = round(self.estimated_cost_usd + other.estimated_cost_usd, 8)


class GeminiTurnOutput(BaseModel):
    text: str = ""
    function_calls: list[GeminiFunctionCall] = Field(default_factory=list)
    raw_model_parts: list[dict[str, Any]] = Field(default_factory=list)
    finish_reason: str | None = None
    usage: GeminiUsage = Field(default_factory=GeminiUsage)


def estimate_gemini_cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    input_rate, output_rate = GEMINI_MODEL_PRICING_PER_1M.get(
        model.strip().lower(),
        (0.30, 2.50),
    )
    cost = (prompt_tokens / 1_000_000.0) * input_rate + (
        completion_tokens / 1_000_000.0
    ) * output_rate
    return round(cost, 8)


def _sanitize_schema_node(node: Any, defs: dict[str, Any]) -> Any:
    """Recursively transform a JSON Schema node into Gemini Schema format."""
    if not isinstance(node, dict):
        return node

    if "$ref" in node and isinstance(node["$ref"], str):
        ref_name = node["$ref"].split("/")[-1]
        if ref_name in defs:
            resolved = copy.deepcopy(defs[ref_name])
            for k, v in node.items():
                if k != "$ref":
                    resolved[k] = v
            return _sanitize_schema_node(resolved, defs)

    nullable = False
    working = dict(node)

    for union_key in ("anyOf", "oneOf"):
        if union_key in working and isinstance(working[union_key], list):
            variants = working.pop(union_key)
            non_null = [v for v in variants if not (isinstance(v, dict) and v.get("type") == "null")]
            if len(non_null) < len(variants):
                nullable = True
            if non_null:
                chosen = copy.deepcopy(non_null[0])
                for k, v in working.items():
                    chosen.setdefault(k, v)
                working = chosen
                # Re-sanitize in case chosen contains $ref or nested union
                result = _sanitize_schema_node(working, defs)
                if nullable and isinstance(result, dict):
                    result["nullable"] = True
                return result

    cleaned: dict[str, Any] = {}
    for key, value in working.items():
        if key in _GEMINI_SCHEMA_DROP_KEYS:
            continue
        if key == "type":
            if isinstance(value, list):
                non_null_types = [t for t in value if t != "null"]
                if "null" in value:
                    nullable = True
                cleaned["type"] = (non_null_types[0] if non_null_types else "string").upper()
            elif isinstance(value, str):
                cleaned["type"] = value.upper()
        elif key == "properties" and isinstance(value, dict):
            cleaned["properties"] = {
                prop: _sanitize_schema_node(prop_schema, defs)
                for prop, prop_schema in value.items()
            }
        elif key == "items":
            cleaned["items"] = _sanitize_schema_node(value, defs)
        elif key == "required" and isinstance(value, list):
            cleaned["required"] = list(value)
        elif key in ("description", "enum", "minimum", "maximum", "format"):
            cleaned[key] = value

    if nullable:
        cleaned["nullable"] = True
    if "type" not in cleaned and "properties" in cleaned:
        cleaned["type"] = "OBJECT"
    return cleaned


def to_gemini_function_declarations(
    function_specs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert provider-neutral tool specs into Gemini `functionDeclarations`."""
    declarations: list[dict[str, Any]] = []
    for spec in function_specs:
        raw_params = spec.get("parameters") or {"type": "object", "properties": {}}
        defs = raw_params.get("$defs") or raw_params.get("definitions") or {}
        sanitized_params = _sanitize_schema_node(raw_params, defs)
        if not isinstance(sanitized_params, dict):
            sanitized_params = {"type": "OBJECT", "properties": {}}
        if sanitized_params.get("type") == "OBJECT" and "properties" not in sanitized_params:
            sanitized_params["properties"] = {}
        decl: dict[str, Any] = {
            "name": spec["name"],
            "description": spec.get("description", ""),
        }
        # Omit empty parameters only if there are truly no properties
        if sanitized_params.get("properties"):
            decl["parameters"] = sanitized_params
        declarations.append(decl)
    return declarations


class GeminiClient:
    """Async REST client for Gemini `generateContent` with tool calling."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 45.0,
        max_retries: int = 4,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = (settings.gemini_api_key if api_key is None else api_key).strip()
        self.model = (settings.gemini_model if model is None else model).strip()
        self.base_url = (settings.gemini_base_url if base_url is None else base_url).rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._transport = transport

    async def generate(
        self,
        *,
        system_prompt: str,
        contents: list[dict[str, Any]],
        function_declarations: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> GeminiTurnOutput:
        if not self.api_key:
            raise GeminiError(
                "GEMINI_API_KEY is not configured. Add it to your .env file."
            )

        payload: dict[str, Any] = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
            },
        }
        if function_declarations:
            payload["tools"] = [{"functionDeclarations": function_declarations}]

        url = f"{self.base_url}/models/{self.model}:generateContent"
        client_kwargs: dict[str, Any] = {"timeout": self.timeout_seconds}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        last_error: str | None = None
        async with httpx.AsyncClient(**client_kwargs) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    response = await client.post(
                        url,
                        headers={"x-goog-api-key": self.api_key},
                        json=payload,
                    )
                except httpx.RequestError as exc:
                    last_error = f"Gemini request error: {exc}"
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.8 * (2**attempt))
                        continue
                    raise GeminiError(last_error) from exc

                if response.status_code in (429, 500, 502, 503, 504):
                    last_error = f"Gemini HTTP {response.status_code}: {response.text[:300]}"
                    if attempt < self.max_retries:
                        delay = 1.5 * (2**attempt)
                        match = re.search(r'"retryDelay"\s*:\s*"([0-9.]+)s"', response.text)
                        if match:
                            delay = max(delay, min(float(match.group(1)) + 1.0, 45.0))
                        await asyncio.sleep(delay)
                        continue
                    raise GeminiError(last_error)

                if response.status_code != 200:
                    raise GeminiError(
                        f"Gemini HTTP {response.status_code}: {response.text[:500]}"
                    )

                data = response.json()
                return self._parse_response(data)

        raise GeminiError(last_error or "Gemini generation failed.")

    def _parse_response(self, data: dict[str, Any]) -> GeminiTurnOutput:
        candidates = data.get("candidates") or []
        if not candidates:
            prompt_feedback = data.get("promptFeedback")
            raise GeminiError(f"Gemini returned no candidates: {prompt_feedback}")

        cand = candidates[0]
        content = cand.get("content") or {}
        parts = list(content.get("parts") or [])

        text_chunks: list[str] = []
        function_calls: list[GeminiFunctionCall] = []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("thought") is True:
                # Skip internal reasoning text from visible replies while keeping raw_model_parts intact
                continue
            if isinstance(part.get("text"), str):
                text_chunks.append(part["text"])
            fc = part.get("functionCall")
            if isinstance(fc, dict) and isinstance(fc.get("name"), str):
                raw_args = fc.get("args")
                args = dict(raw_args) if isinstance(raw_args, dict) else {}
                function_calls.append(GeminiFunctionCall(name=fc["name"], args=args))

        usage_meta = data.get("usageMetadata") or {}
        prompt_tokens = int(usage_meta.get("promptTokenCount") or 0)
        completion_tokens = int(usage_meta.get("candidatesTokenCount") or 0)
        thoughts_tokens = int(usage_meta.get("thoughtsTokenCount") or 0)
        total_completion = completion_tokens + thoughts_tokens
        total_tokens = int(usage_meta.get("totalTokenCount") or (prompt_tokens + total_completion))

        usage = GeminiUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=total_completion,
            total_tokens=total_tokens,
            estimated_cost_usd=estimate_gemini_cost_usd(
                self.model, prompt_tokens, total_completion
            ),
        )

        return GeminiTurnOutput(
            text="".join(text_chunks).strip(),
            function_calls=function_calls,
            raw_model_parts=parts,
            finish_reason=cand.get("finishReason"),
            usage=usage,
        )
