"""FastMCP stdio server exposing Esselunga search/offers/cart tools (no checkout)."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any

from mcp.server.fastmcp import FastMCP

from .client import EsselungaClient
from .config import Settings
from .errors import EsselungaError, redact
from .session import cookie_values
from .shop import Shop

log = logging.getLogger("esselunga_mcp")

INSTRUCTIONS = """\
Esselunga Spesa Online (Italian supermarket) tools: search products, prices and offers,
read product details, view and edit the shopping cart (trolley).
- Prices are in EUR. Compare products by `unit_price` (EUR/kg, EUR/l), not pack price.
- `set_cart_quantity` SETS the quantity (it does not add): check `in_cart_qty` or
  `get_cart` first. Quantity 0 removes the product.
- Cart prices are ESTIMATES (the cart API has no prices; they come from the catalogue).
- Checkout, delivery/pick-up slot, payment, orders, coupons and account changes are
  INTENTIONALLY UNSUPPORTED: the human must complete them on the Esselunga website.
- On a session-expired error, relay the message to the user (re-login in the browser with
  "Ricordami" and re-export cookies); do not retry in a loop.
"""

_shop: Shop | None = None
_shop_factory: Callable[[], Shop] | None = None


def _default_factory() -> Shop:
    return Shop(EsselungaClient(Settings.from_env()))


def set_shop_factory(factory: Callable[[], Shop] | None) -> None:
    """Override how the (lazy) Shop is built; used by tests."""
    global _shop, _shop_factory
    _shop = None
    _shop_factory = factory


def get_shop() -> Shop:
    global _shop
    if _shop is None:
        _shop = (_shop_factory or _default_factory)()
    return _shop


def _safe(fn: Callable[[Shop], dict[str, Any]]) -> dict[str, Any]:
    shop: Shop | None = None
    try:
        shop = get_shop()
        return fn(shop)
    except EsselungaError as exc:
        return {"error": _redact(str(exc), shop)}
    except ValueError as exc:  # config / argument problems
        return {"error": _redact(str(exc), shop)}
    except Exception as exc:  # never leak internals/secrets
        log.exception("Unexpected error in tool")
        return {"error": _redact(f"Errore interno ({type(exc).__name__}).", shop)}


def _redact(text: str, shop: Shop | None) -> str:
    if shop is None:
        return text
    return redact(text, cookie_values(shop.client.jar))


mcp = FastMCP("esselunga", instructions=INSTRUCTIONS)


@mcp.tool()
def search_products(
    query: str,
    only_offers: bool = False,
    offer_type: str | None = None,
    category: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Search Esselunga products (Italian query, e.g. "latte parzialmente scremato").

    Returns compact items: product_id (use it for the cart), code (use it for
    get_product), name, brand, size, price, discounted_price, on_offer,
    discount_pct, unit_price (e.g. "1,69 € / l"), offers, out_of_stock,
    limits (purchase limits), in_cart_qty. Also `available_offer_types` and
    `available_categories` facets (ids usable as offer_type / category).
    only_offers=True keeps only promoted products (all offer types);
    offer_type filters one type (e.g. "PREZZI CORTI", "SCONTO FIDATY",
    "PUNTI FRAGOLA"). limit max 50; use offset to page.
    """
    return _safe(
        lambda s: s.search_products(
            query,
            only_offers=only_offers,
            offer_type=offer_type,
            category=category,
            limit=limit,
            offset=offset,
        )
    )


@mcp.tool()
def list_offers(
    offer_type: str | None = None,
    query: str = "",
    category: str | None = None,
    limit: int = 30,
    offset: int = 0,
) -> dict[str, Any]:
    """List products on offer, sorted by discount_pct then price_cut (within the page).

    offer_type: one of the ids in `available_offer_types` (e.g. "PREZZI CORTI",
    "SCONTO FIDATY", "PUNTI FRAGOLA"); omit for all offer types.
    query: an empty query returns nothing (the site gives 0 results), so pass a
    generic word (e.g. "latte", "pasta", "biscotti") or a category id.
    `price_cut` is true only when the price is actually lowered (PUNTI FRAGOLA
    offers give points, not a lower price). limit max 50.
    """
    return _safe(
        lambda s: s.list_offers(
            offer_type=offer_type, query=query, category=category, limit=limit, offset=offset
        )
    )


@mcp.tool()
def get_product(code: str) -> dict[str, Any]:
    """Product details by `code` (from search results): same fields as search
    plus `details` (description, ingredients, storage; plain text, truncated)."""
    return _safe(lambda s: s.get_product(code))


@mcp.tool()
def get_cart() -> dict[str, Any]:
    """Current cart: items with quantity and ESTIMATED unit_price/line_total, and
    estimated_total. Requires a valid session (cookies exported from the browser)."""
    return _safe(lambda s: s.get_cart())


@mcp.tool()
def set_cart_quantity(product_id: int, quantity: int) -> dict[str, Any]:
    """SET (not add) the cart quantity of a product (product_id from search).

    quantity is the final desired quantity; 0 removes the product. A safety
    maximum per product applies. Returns the resulting cart line and the cart
    total quantity; a `warning` appears if the site applied a different quantity.
    """
    return _safe(lambda s: s.set_cart_quantity(product_id, quantity))


@mcp.tool()
def remove_from_cart(product_id: int) -> dict[str, Any]:
    """Remove a product (by product_id) from the cart. No-op if it is not in the cart."""
    return _safe(lambda s: s.remove_from_cart(product_id))


def main() -> None:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # httpx logs full request lines at INFO; keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    mcp.run("stdio")


if __name__ == "__main__":
    main()
