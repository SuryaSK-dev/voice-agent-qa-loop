"""FastAPI mock order service exposed to Bolna as a custom tool."""

import os
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query

from backend.orders import lookup_order

load_dotenv()

app = FastAPI(
    title="Mock Order Status API",
    description="Deterministic mock order lookup service for Bolna voice agent QA.",
    version="0.1.0",
)


def verify_api_secret(
    x_api_secret: str | None = Header(default=None),
) -> None:
    """Validate X-API-Secret header only when ORDER_API_SECRET is configured."""
    expected_secret = os.getenv("ORDER_API_SECRET", "").strip()
    if expected_secret and x_api_secret != expected_secret:
        raise HTTPException(status_code=401, detail="Invalid API secret")


@app.get("/health")
def health() -> dict[str, str]:
    """Simple liveness endpoint."""
    return {"status": "ok"}


@app.get("/lookup_order", dependencies=[Depends(verify_api_secret)])
def get_order_status(
    order_id: str = Query(default="", description="Order ID provided by the caller"),
) -> dict:
    """Look up a single order by ID, returning HTTP 200 JSON even when not found."""
    return lookup_order(order_id)
