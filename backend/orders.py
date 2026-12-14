"""Mock order dataset and lookup logic shared by FastAPI and the test harness."""

from typing import Any

MOCK_ORDERS: dict[str, dict[str, str]] = {
    "1042": {
        "order_id": "1042",
        "status": "shipped",
        "eta": "2026-12-16",
        "carrier": "BlueDart",
        "item_name": "Wireless Noise-Canceling Headphones",
    },
    "1043": {
        "order_id": "1043",
        "status": "processing",
        "eta": "2026-12-18",
        "carrier": "Not yet assigned",
        "item_name": "Mechanical Keyboard (TKL)",
    },
    "1044": {
        "order_id": "1044",
        "status": "out_for_delivery",
        "eta": "Today by 8:00 PM",
        "carrier": "Delhivery",
        "item_name": "USB-C 65W GaN Charger",
    },
    "1045": {
        "order_id": "1045",
        "status": "delayed",
        "eta": "2026-12-20",
        "carrier": "DTDC",
        "item_name": "27-inch Monitor Stand",
    },
    "1046": {
        "order_id": "1046",
        "status": "cancelled",
        "eta": "N/A",
        "carrier": "N/A",
        "item_name": "Ergonomic Mouse",
    },
    "1047": {
        "order_id": "1047",
        "status": "cod_pending",
        "eta": "2026-12-17",
        "carrier": "Ekart",
        "item_name": "Laptop Backpack (15.6 inch)",
    },
    "1048": {
        "order_id": "1048",
        "status": "shipped",
        "eta": "2026-12-15",
        "carrier": "Xpressbees",
        "item_name": "Stainless Steel Water Bottle",
    },
    "1049": {
        "order_id": "1049",
        "status": "delayed",
        "eta": "2026-12-21",
        "carrier": "BlueDart",
        "item_name": "Smart LED Desk Lamp",
    },
}


def lookup_order(order_id: str) -> dict[str, Any]:
    """Return mock order details or a structured not-found payload."""
    cleaned_id = order_id.strip()
    if not cleaned_id:
        return {
            "found": False,
            "order_id": "",
            "status": "invalid_input",
            "message": "No order ID was provided. Ask the caller for their order ID.",
        }

    order = MOCK_ORDERS.get(cleaned_id)
    if order is None:
        return {
            "found": False,
            "order_id": cleaned_id,
            "status": "not_found",
            "message": (
                f"No order found with ID {cleaned_id}. "
                "Ask the caller to double-check the order number."
            ),
        }

    return {"found": True, **order}
