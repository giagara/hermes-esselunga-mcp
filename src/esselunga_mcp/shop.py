"""Tool logic (independent from MCP, easy to test): search, offers, cart."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from . import models
from .client import EsselungaClient
from .errors import EsselungaError

MAX_LIMIT = 50
PRICE_TTL_SECONDS = 600.0
_PROBE_LENGTH = 1


def _clamp_limit(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


def _clamp_offset(offset: int) -> int:
    return max(0, int(offset))


class Shop:
    def __init__(
        self, client: EsselungaClient, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.client = client
        self._clock = clock
        # product_id -> (timestamp, compact item)
        self._price_cache: dict[int, tuple[float, dict[str, Any]]] = {}

    # ------------------------------------------------------------ price cache
    def _remember(self, items: list[dict[str, Any]]) -> None:
        now = self._clock()
        for item in items:
            pid = item.get("product_id")
            if pid is not None and item.get("discounted_price") is not None:
                self._price_cache[pid] = (now, item)

    def _cached(self, product_id: int) -> dict[str, Any] | None:
        hit = self._price_cache.get(product_id)
        if hit and self._clock() - hit[0] < PRICE_TTL_SECONDS:
            return hit[1]
        return None

    # ----------------------------------------------------------------- search
    def _discover_promo_ids(self, query: str, category: str | None) -> list[str]:
        """Promo ids present for this query, read from the facets of an unfiltered page."""
        probe = self.client.search(
            query, start=0, length=_PROBE_LENGTH, filters=models.build_filters(category=category)
        )
        return [f["id"] for f in models.promo_facets(probe)]

    def search_products(
        self,
        query: str,
        *,
        only_offers: bool = False,
        offer_type: str | None = None,
        category: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        limit, offset = _clamp_limit(limit), _clamp_offset(offset)
        query = (query or "").strip()
        if not query and not category:
            # Verified live: an empty query returns 0 results with HTTP 200, no error.
            return {
                "total": 0,
                "offset": offset,
                "items": [],
                "available_offer_types": [],
                "available_categories": [],
                "note": (
                    "Una ricerca vuota non restituisce nulla: passa una parola generica "
                    '(es. "latte", "pasta", "biscotti") oppure una categoria.'
                ),
            }
        promo_ids: list[str] | None = None
        if offer_type:
            promo_ids = [offer_type]
        elif only_offers:
            promo_ids = self._discover_promo_ids(query, category)
            if not promo_ids:
                return {
                    "total": 0,
                    "offset": offset,
                    "items": [],
                    "available_offer_types": [],
                    "available_categories": [],
                    "note": "Nessuna offerta trovata per questa ricerca.",
                }
        data = self.client.search(
            query,
            start=offset,
            length=limit,
            filters=models.build_filters(promo_ids=promo_ids, category=category),
        )
        result = models.compact_search(data, offset=offset)
        self._remember(result["items"])
        return result

    def list_offers(
        self,
        *,
        offer_type: str | None = None,
        query: str = "",
        category: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> dict[str, Any]:
        result = self.search_products(
            query,
            only_offers=True,
            offer_type=offer_type,
            category=category,
            limit=limit,
            offset=offset,
        )
        result["items"].sort(
            key=lambda i: (i.get("discount_pct") or 0, bool(i.get("price_cut"))), reverse=True
        )
        return result

    def get_product(self, code: str) -> dict[str, Any]:
        item = models.compact_detail(self.client.product_detail(code))
        self._remember([item])
        return item

    # ------------------------------------------------------------------- cart
    def _lookup_price(self, item: dict[str, Any]) -> dict[str, Any] | None:
        pid = item.get("product_id")
        if pid is None:
            return None
        cached = self._cached(pid)
        if cached:
            return cached
        # Exact lookup by product code first (the cart provides productCode): 1 request.
        code = item.get("code")
        if code:
            try:
                detail = models.compact_product(
                    self.client.product_detail(str(code)).get("displayableProduct") or {}
                )
            except EsselungaError:
                detail = {}
            if detail.get("product_id") == pid and detail.get("discounted_price") is not None:
                self._remember([detail])
                return detail
        # Fallback: search by description (the cart has no prices) and match by product_id.
        name = (item.get("name") or "").strip()
        if name:
            try:
                data = self.client.search(name, start=0, length=10)
                found = models.compact_search(data)["items"]
                self._remember(found)
                return self._cached(pid)
            except EsselungaError:
                pass
        return None

    def get_cart(self) -> dict[str, Any]:
        trolley = self.client.get_trolley()
        items = []
        estimated_total = 0.0
        priced = unpriced = 0
        for raw in trolley.get("trolleyItems") or []:
            if not isinstance(raw, dict):
                continue
            line = models.compact_trolley_item(raw)
            info = self._lookup_price(line)
            unit = info.get("discounted_price") if info else None
            if unit is not None:
                line["unit_price"] = unit
                line["line_total"] = round(unit * line["quantity"], 2)
                if info.get("unit_price"):
                    line["price_per_unit"] = info["unit_price"]
                if info.get("on_offer"):
                    line["offers"] = info.get("offers") or []
                if info.get("variable_weight"):
                    line["variable_weight"] = True
                if not line.get("code"):
                    line["code"] = info.get("code")
                estimated_total += line["line_total"]
                priced += 1
            else:
                line["unit_price"] = None
                line["line_total"] = None
                unpriced += 1
            items.append(line)
        return {
            "total_quantity": trolley.get("totalQuantity", sum(i["quantity"] for i in items)),
            "items": items,
            "estimated_total": round(estimated_total, 2),
            "priced_items": priced,
            "unpriced_items": unpriced,
            "note": (
                "Prezzi stimati: il carrello Esselunga non espone i prezzi, sono ricavati dal "
                "catalogo (possono variare per peso variabile, promo a soglia, punti)."
            ),
        }

    def _validate_qty(self, product_id: Any, quantity: Any) -> None:
        if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id <= 0:
            raise EsselungaError("product_id deve essere un intero positivo.")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
            raise EsselungaError("quantity deve essere un intero >= 0 (0 = rimuovi).")
        max_qty = self.client.settings.max_qty_per_item
        if quantity > max_qty:
            raise EsselungaError(
                f"Quantità {quantity} oltre il limite di sicurezza ({max_qty} per prodotto). "
                "Chiedi conferma all'utente o riduci la quantità."
            )

    def set_cart_quantity(self, product_id: int, quantity: int) -> dict[str, Any]:
        self._validate_qty(product_id, quantity)
        if quantity == 0:
            return self.remove_from_cart(product_id)
        resp = self.client.set_item_qty(product_id, quantity)
        trolley = self.client.get_trolley()
        current = models.find_trolley_item(trolley, product_id)
        result: dict[str, Any] = {
            "product_id": product_id,
            "requested_quantity": quantity,
            "line": models.compact_trolley_item(current) if current else None,
            "cart_total_quantity": trolley.get("totalQuantity"),
        }
        feedback = _feedback_texts(resp.get("feedbackMessages"))
        if feedback:
            result["feedback"] = feedback
        if current is None:
            result["warning"] = "Il prodotto non risulta nel carrello dopo l'operazione."
        elif current.get("quantity") != quantity:
            result["warning"] = (
                f"Quantità effettiva nel carrello: {current.get('quantity')} "
                f"(richiesta {quantity}); probabile limite di acquisto."
            )
        return result

    def remove_from_cart(self, product_id: int) -> dict[str, Any]:
        if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id <= 0:
            raise EsselungaError("product_id deve essere un intero positivo.")
        trolley = self.client.get_trolley()
        current = models.find_trolley_item(trolley, product_id)
        if current is None:
            return {
                "product_id": product_id,
                "removed": False,
                "message": "Prodotto non presente nel carrello: nessuna modifica.",
                "cart_total_quantity": trolley.get("totalQuantity"),
            }
        self.client.delete_item(int(current["trolleyItemId"]))
        after = self.client.get_trolley()
        return {
            "product_id": product_id,
            "removed": True,
            "removed_quantity": current.get("quantity"),
            "cart_total_quantity": after.get("totalQuantity"),
        }


def _feedback_texts(messages: Any) -> list[str]:
    out = []
    for msg in messages or []:
        if isinstance(msg, dict):
            text = msg.get("message") or msg.get("text") or msg.get("description")
            if text:
                out.append(str(text)[:300])
        elif msg:
            out.append(str(msg)[:300])
    return out
