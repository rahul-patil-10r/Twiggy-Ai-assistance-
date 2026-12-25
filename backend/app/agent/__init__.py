"""Phase 6 — Genie AI Agent (Layer 3: THE MANNERS / UX).

Genie connects exclusively to our `/mcp` server via `GenieMCPClient`.
"""

from backend.app.agent.gemini_client import (
    GeminiClient,
    GeminiError,
    GeminiTurnOutput,
    GeminiUsage,
    estimate_gemini_cost_usd,
    to_gemini_function_declarations,
)
from backend.app.agent.genie import GenieAgent, GenieStreamEvent, GenieTurnResult
from backend.app.agent.mcp_client import (
    GenieMCPClient,
    MCPToolCallTrace,
    MCPToolDescriptor,
    extract_guardrail_flags,
)
from backend.app.agent.prompts import GENIE_BASE_SYSTEM_PROMPT, build_system_prompt

__all__ = [
    "GENIE_BASE_SYSTEM_PROMPT",
    "GeminiClient",
    "GeminiError",
    "GeminiTurnOutput",
    "GeminiUsage",
    "GenieAgent",
    "GenieMCPClient",
    "GenieStreamEvent",
    "GenieTurnResult",
    "MCPToolCallTrace",
    "MCPToolDescriptor",
    "build_system_prompt",
    "estimate_gemini_cost_usd",
    "extract_guardrail_flags",
    "to_gemini_function_declarations",
]
