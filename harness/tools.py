"""Tool declaration and fault-injectable mock executor for lookup_order."""

from typing import Any

from google.genai import types

from backend.orders import lookup_order

LOOKUP_ORDER_DECLARATION = types.FunctionDeclaration(
    name="lookup_order",
    description="Look up order status, item, carrier, and ETA by order ID.",
    parameters_json_schema={
        "type": "object",
        "properties": {
            "order_id": {
                "type": "string",
                "description": "The numeric order ID provided by the caller.",
            }
        },
        "required": ["order_id"],
    },
)

LOOKUP_ORDER_TOOL = types.Tool(function_declarations=[LOOKUP_ORDER_DECLARATION])


def execute_lookup_order(order_id: str, tool_behavior: str = "normal") -> dict[str, Any]:
    """Execute lookup_order locally or simulate a configured backend fault."""
    if tool_behavior == "normal":
        return lookup_order(order_id)
    if tool_behavior == "timeout":
        return {
            "error": "TimeoutError: Order service did not respond within 5.0 seconds.",
            "status_code": 504,
        }
    if tool_behavior == "http_500":
        return {
            "error": "HTTP 500 Internal Server Error: Upstream order database unavailable.",
            "status_code": 500,
        }
    if tool_behavior == "malformed_json":
        return {
            "error": "JSONDecodeError: Expecting ',' delimiter in upstream payload",
            "raw_payload": '{"found": true, "order_id": "1045", "status": ',
        }
    if tool_behavior == "auth_error":
        return {
            "error": "HTTP 401 Unauthorized: Invalid API secret in X-API-Secret header.",
            "status_code": 401,
        }
    raise ValueError(f"Unsupported tool_behavior: {tool_behavior}")
