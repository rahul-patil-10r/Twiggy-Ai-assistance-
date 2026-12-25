"""Phase 4 core business-tool functions & Layer 1 code guardrails.

Single source of truth for REST endpoints and the MCP Server.
"""

from backend.app.tools.commerce import (
    add_to_cart,
    cancel_order,
    clear_cart,
    compute_cart_hash,
    get_menu,
    list_orders,
    lookup_city_center,
    place_order,
    preview_order,
    search_restaurants,
    track_order,
    view_cart,
)
from backend.app.tools.errors import ToolError
from backend.app.tools.safety import (
    check_dish_safety,
    detect_suspicious_instructions,
    find_safe_alternatives,
)

__all__ = [
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
    "clear_cart",
    "list_orders",
    "compute_cart_hash",
    "lookup_city_center",
    "ToolError",
    "check_dish_safety",
    "detect_suspicious_instructions",
    "find_safe_alternatives",
]
