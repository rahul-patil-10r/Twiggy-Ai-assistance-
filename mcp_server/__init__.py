"""Standalone Twiggy Remote Streamable HTTP MCP Server (Layer 2: THE DOORWAY).

Completely decoupled from the backend database and business-logic package:
every authenticated MCP tool call forwards the caller's Bearer JWT token over
HTTP to `BACKEND_API_URL`, where Layer 1 guardrails execute authoritatively.
"""
