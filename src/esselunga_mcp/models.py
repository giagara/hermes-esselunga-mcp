"""Pure functions mapping raw API payloads to compact, agent-friendly dicts."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Any

PROMO_FACET = "MSF_PROMO"
CATEGORY_FACET = "MSF_CATEGORY"
DETAILS_MAX_CHARS = 1500

_PROMO_PREFIX_RE = re.compile(r"^\s*\d+\s*-\s*")
_STRONG_END = "\x00"
_WS_RE = re.compile(r"[ \t ]+")


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def clean_label(label: Any) -> str | None:
    """'1,69 € / l ' -> '1,69 € / l'."""
    if not label:
        return None
    text = _WS_RE.sub(" ", str(label)).strip()
    return text or None


def discount_pct(price: float | None, discounted: float | None) -> int:
    if not price or discounted is None or discounted >= price or price <= 0:
        return 0
    return round((price - discounted) / price * 100)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def compact_product(entity: dict[str, Any]) -> dict[str, Any]:
    """Map a search/detail ``entity`` to the compact item shape."""
    price = _num(entity.get("price"))
    discounted = _num(entity.get("discountedPrice"))
    if discounted is None:
        discounted = price
    promos = entity.get("promotionsDetail") or []
    values = entity.get("values") or []

    offers = [
        _PROMO_PREFIX_RE.sub("", str(p.get("description") or "")).strip()
        for p in promos
        if isinstance(p, dict)
    ]
    offers += [
        str(v.get("text")).strip()
        for v in values
        if isinstance(v, dict) and v.get("messageType") in ("PROMO", "RULE") and v.get("text")
    ]
    limits = [
        str(v.get("text")).strip()
        for v in values
        if isinstance(v, dict) and v.get("messageType") == "LIMITS" and v.get("text")
    ]
    on_offer = bool((price is not None and discounted is not None and discounted < price) or promos)
    unit_value = entity.get("unitValue")
    unit_text = entity.get("unitText")
    size = f"{unit_value} {unit_text}".strip() if unit_value and unit_text else None
    product_id = entity.get("id", entity.get("productId"))

    return {
        "product_id": int(product_id) if product_id is not None else None,
        "code": entity.get("code"),
        "name": entity.get("description"),
        "brand": entity.get("brand"),
        "size": size,
        "price": price,
        "discounted_price": discounted,
        "on_offer": on_offer,
        "discount_pct": discount_pct(price, discounted),
        "price_cut": bool(price is not None and discounted is not None and discounted < price),
        "unit_price": clean_label(entity.get("label")),
        "offers": _dedupe(offers),
        "out_of_stock": bool(entity.get("outOfStock")),
        "variable_weight": bool(entity.get("variableWeight")),
        "limits": _dedupe(limits),
        "in_cart_qty": int(entity.get("trolleyItemQuantity") or 0),
    }


def _facet_list(data: dict[str, Any], facet_type: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for manager in data.get("filterManagers") or []:
        for flt in (manager or {}).get("filterList") or []:
            if not isinstance(flt, dict) or flt.get("type") != facet_type:
                continue
            for key in ("items", "categories", "tags"):
                for item in flt.get(key) or []:
                    if isinstance(item, dict) and item.get("id") is not None:
                        out.append({"id": str(item["id"]), "count": int(item.get("count") or 0)})
    return out


def promo_facets(data: dict[str, Any]) -> list[dict[str, Any]]:
    return _facet_list(data, PROMO_FACET)


def category_facets(data: dict[str, Any]) -> list[dict[str, Any]]:
    return _facet_list(data, CATEGORY_FACET)


def build_filters(
    *, promo_ids: list[str] | None = None, category: str | None = None
) -> list[dict[str, Any]]:
    filters: list[dict[str, Any]] = []
    if promo_ids:
        filters.append({"type": PROMO_FACET, "ids": list(promo_ids)})
    if category:
        filters.append({"type": CATEGORY_FACET, "ids": [category]})
    return filters


def compact_search(data: dict[str, Any], *, offset: int = 0) -> dict[str, Any]:
    displayables = data.get("displayables") or {}
    entities = displayables.get("entities") or []
    return {
        "total": int(displayables.get("rowCount") or 0),
        "offset": offset,
        "items": [compact_product(e) for e in entities if isinstance(e, dict)],
        "available_offer_types": promo_facets(data),
        "available_categories": category_facets(data),
    }


class _TextExtractor(HTMLParser):
    _BREAKS = frozenset({"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "ul", "ol"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self._BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BREAKS:
            self.parts.append("\n")
        elif tag == "strong":
            self.parts.append(_STRONG_END)

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(value: Any) -> str:
    if not value:
        return ""
    parser = _TextExtractor()
    parser.feed(str(value))
    parser.close()
    text = html.unescape("".join(parser.parts))
    lines = [_WS_RE.sub(" ", line).strip() for line in text.splitlines()]
    out = "\n".join(line for line in lines if line)
    # A bold heading followed by a line break becomes "Heading: value".
    out = out.replace(_STRONG_END + "\n", ": ").replace(_STRONG_END, "")
    return out.replace(":: ", ": ")


def truncate(text: str, max_chars: int = DETAILS_MAX_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def compact_detail(data: dict[str, Any], *, max_chars: int = DETAILS_MAX_CHARS) -> dict[str, Any]:
    item = compact_product(data.get("displayableProduct") or {})
    sections = []
    for info in data.get("informations") or []:
        if not isinstance(info, dict):
            continue
        body = html_to_text(info.get("value"))
        if body:
            label = str(info.get("label") or "").strip()
            sections.append(f"[{label}]\n{body}" if label else body)
    item["details"] = truncate("\n\n".join(sections), max_chars)
    return item


def compact_trolley_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "trolley_item_id": item.get("trolleyItemId"),
        "product_id": item.get("productId"),
        "code": item.get("productCode"),
        "name": item.get("description"),
        "brand": item.get("brand"),
        "quantity": item.get("quantity") or 0,
    }


def find_trolley_item(trolley: dict[str, Any], product_id: int) -> dict[str, Any] | None:
    for item in trolley.get("trolleyItems") or []:
        if isinstance(item, dict) and item.get("productId") == product_id:
            return item
    return None
