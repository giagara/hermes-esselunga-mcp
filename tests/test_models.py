from esselunga_mcp import models
from tests.conftest import load_fixture


def test_compact_search_plain_fixture():
    data = load_fixture("search_facet.json")
    out = models.compact_search(data, offset=0)
    assert out["total"] == 51
    assert out["offset"] == 0
    assert len(out["items"]) == 5
    first = out["items"][0]
    assert first == {
        "product_id": 5426400,
        "code": "302042",
        "name": "Arborea Latte Parzialmente Scremato UHT a Lunga Conservazione 1000 ml",
        "brand": "Arborea",
        "size": "1 l",
        "price": 1.69,
        "discounted_price": 1.69,
        "on_offer": False,
        "discount_pct": 0,
        "price_cut": False,
        "unit_price": "1,69 € / l",
        "offers": [],
        "out_of_stock": False,
        "variable_weight": False,
        "limits": [
            "Puoi acquistare al massimo 12 unità di prodotti appartenenti al gruppo "
            "'Latte lunga conservazione'."
        ],
        "in_cart_qty": 0,
    }
    # PRODUCT_TITLE messages are neither offers nor limits
    third = out["items"][2]
    assert third["offers"] == [] and len(third["limits"]) == 1
    assert out["items"][3]["size"] == "500 ml"
    assert out["items"][3]["unit_price"] == "1,38 € / l"


def test_facets_plain_fixture():
    data = load_fixture("search_facet.json")
    assert models.promo_facets(data) == [{"id": "PREZZI CORTI", "count": 2}]
    cats = models.category_facets(data)
    assert {"id": "Latte, Yogurt e Uova", "count": 51} in cats
    assert len(cats) == 7


def test_compact_search_promo_fixture():
    data = load_fixture("search_facet_promo.json")
    out = models.compact_search(data, offset=0)
    assert out["total"] == 23 and len(out["items"]) == 23
    assert all(i["on_offer"] for i in out["items"])
    item = next(i for i in out["items"] if i["code"] == "302075")
    assert item["price"] == 1.99 and item["discounted_price"] == 1.59
    assert item["discount_pct"] == 20
    assert item["offers"][0] == "Prezzo Imposto Vepr N"
    assert any(o.startswith("Il prezzo finale e' gia' scontato") for o in item["offers"])
    rule = next(i for i in out["items"] if i["code"] == "253253")
    assert any("Nestlé" in o for o in rule["offers"])
    assert out["available_offer_types"] == [{"id": "PREZZI CORTI", "count": 23}]


def test_on_offer_with_promotions_but_same_price():
    entity = {
        "id": 1,
        "price": 2.0,
        "discountedPrice": 2.0,
        "promotionsDetail": [{"description": "Punti Fragola x2", "promoType": "POINTS"}],
    }
    item = models.compact_product(entity)
    assert item["on_offer"] is True and item["discount_pct"] == 0
    assert item["price_cut"] is False
    assert item["offers"] == ["Punti Fragola x2"]


def test_missing_discounted_price_falls_back_to_price():
    item = models.compact_product({"id": 2, "price": 3.5, "discountedPrice": None})
    assert item["discounted_price"] == 3.5 and item["on_offer"] is False
    assert item["price_cut"] is False


def test_price_cut_true_when_discounted():
    item = models.compact_product({"id": 3, "price": 2.0, "discountedPrice": 1.5})
    assert item["price_cut"] is True and item["discount_pct"] == 25


def test_compact_detail_fixture():
    data = load_fixture("product_detail.json")
    item = models.compact_detail(data)
    assert item["product_id"] == 5776216
    assert item["code"] == "371021"
    assert item["price"] == 0.3
    assert item["unit_price"] == "0,30 € / kg"
    assert item["limits"] == [
        "Puoi acquistare al massimo 10 unità di prodotti appartenenti al gruppo 'Sale'."
    ]
    details = item["details"]
    assert "<" not in details and "&#" not in details
    assert "Denominazione di Vendita: Sale marino alimentare fino" in details
    assert "Quantità: 1000 g" in details
    assert "[Ingredienti]" in details
    assert len(details) <= models.DETAILS_MAX_CHARS


def test_details_truncation():
    data = load_fixture("product_detail.json")
    item = models.compact_detail(data, max_chars=100)
    assert len(item["details"]) <= 100 and item["details"].endswith("…")


def test_trolley_mapping():
    trolley = load_fixture("trolley.json")
    raw = models.find_trolley_item(trolley, 5776216)
    assert raw is not None
    assert models.compact_trolley_item(raw) == {
        "trolley_item_id": 333,
        "product_id": 5776216,
        "code": "371021",
        "name": "Smart Sale marino alimentare fino 1000 g",
        "brand": "Smart",
        "quantity": 1,
    }
    assert models.find_trolley_item(trolley, 1) is None


def test_build_filters():
    assert models.build_filters() == []
    assert models.build_filters(
        promo_ids=["PREZZI CORTI", "SCONTO FIDATY"], category="Latte, Yogurt e Uova"
    ) == [
        {"type": "MSF_PROMO", "ids": ["PREZZI CORTI", "SCONTO FIDATY"]},
        {"type": "MSF_CATEGORY", "ids": ["Latte, Yogurt e Uova"]},
    ]


def test_clean_label_and_discount():
    assert models.clean_label("1,69 € / l ") == "1,69 € / l"
    assert models.clean_label(None) is None
    assert models.discount_pct(11.94, 8.34) == 30
    assert models.discount_pct(0, 0) == 0
    assert models.discount_pct(1.0, 1.2) == 0
