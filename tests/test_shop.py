import copy
import json

import httpx
import pytest
import respx

from esselunga_mcp.errors import EsselungaError
from esselunga_mcp.shop import PRICE_TTL_SECONDS, Shop
from tests.conftest import BASE, load_fixture, search_payload

SALT = load_fixture("product_detail.json")["displayableProduct"]


def bodies(route):
    return [json.loads(c.request.content) for c in route.calls]


def trolley_with(qty=1, product_id=5776216, item_id=333):
    t = copy.deepcopy(load_fixture("trolley.json"))
    t["trolleyItems"][0]["quantity"] = qty
    t["trolleyItems"][0]["productId"] = product_id
    t["trolleyItems"][0]["trolleyItemId"] = item_id
    t["totalQuantity"] = qty
    return t


def empty_trolley():
    t = copy.deepcopy(load_fixture("trolley.json"))
    t["trolleyItems"] = []
    t["totalQuantity"] = 0
    return t


# ------------------------------------------------------------------- search
def test_search_products_plain(shop):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=load_fixture("search_facet.json"))
        )
        out = shop.search_products("latte", limit=5)
    assert bodies(route) == [{"query": "latte", "start": 0, "length": 5, "filters": []}]
    assert out["total"] == 51 and len(out["items"]) == 5
    assert out["available_offer_types"] == [{"id": "PREZZI CORTI", "count": 2}]


def test_only_offers_uses_all_promo_ids_from_unfiltered_page(shop):
    probe = search_payload(promo_ids=["PREZZI CORTI", "SCONTO FIDATY", "PUNTI FRAGOLA"])
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            side_effect=[
                httpx.Response(200, json=probe),
                httpx.Response(200, json=load_fixture("search_facet_promo.json")),
            ]
        )
        out = shop.search_products(
            "latte", only_offers=True, category="Latte, Yogurt e Uova", limit=10, offset=20
        )
    probe_body, real_body = bodies(route)
    assert probe_body["filters"] == [{"type": "MSF_CATEGORY", "ids": ["Latte, Yogurt e Uova"]}]
    assert probe_body["start"] == 0
    assert real_body == {
        "query": "latte",
        "start": 20,
        "length": 10,
        "filters": [
            {"type": "MSF_PROMO", "ids": ["PREZZI CORTI", "SCONTO FIDATY", "PUNTI FRAGOLA"]},
            {"type": "MSF_CATEGORY", "ids": ["Latte, Yogurt e Uova"]},
        ],
    }
    assert out["offset"] == 20 and all(i["on_offer"] for i in out["items"])


def test_only_offers_without_any_promo_returns_empty(shop):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload(promo_ids=[]))
        )
        out = shop.search_products("sale", only_offers=True)
    assert route.call_count == 1
    assert out["total"] == 0 and out["items"] == []


def test_offer_type_filter_single_call(shop):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=load_fixture("search_facet_promo.json"))
        )
        shop.search_products("latte", offer_type="SCONTO FIDATY")
    assert route.call_count == 1
    assert bodies(route)[0]["filters"] == [{"type": "MSF_PROMO", "ids": ["SCONTO FIDATY"]}]


def test_limit_and_offset_clamped(shop):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=load_fixture("search_facet.json"))
        )
        shop.search_products("latte", limit=500, offset=-3)
    body = bodies(route)[0]
    assert body["length"] == 50 and body["start"] == 0


def test_list_offers_sorted(shop):
    probe = search_payload(promo_ids=["PREZZI CORTI"])
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            side_effect=[
                httpx.Response(200, json=probe),
                httpx.Response(200, json=load_fixture("search_facet_promo.json")),
            ]
        )
        out = shop.list_offers(query="latte")
    assert bodies(route)[1]["length"] == 30
    assert bodies(route)[1]["filters"] == [{"type": "MSF_PROMO", "ids": ["PREZZI CORTI"]}]
    pcts = [i["discount_pct"] for i in out["items"]]
    assert pcts == sorted(pcts, reverse=True) and pcts[0] > pcts[-1]


def test_list_offers_ties_prefer_price_cut(shop):
    points = {"id": 1, "price": 3.0, "discountedPrice": 3.0, "promotionsDetail": [{}]}
    cut = {"id": 2, "price": 3.0, "discountedPrice": 2.99}  # rounds to 0%
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload([points, cut]))
        )
        out = shop.list_offers(offer_type="PUNTI FRAGOLA", query="latte")
    assert [i["discount_pct"] for i in out["items"]] == [0, 0]
    assert [i["product_id"] for i in out["items"]] == [2, 1]
    assert out["items"][0]["price_cut"] is True and out["items"][1]["price_cut"] is False


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_query_without_category_skips_api(shop, query):
    with respx.mock() as router:
        out = shop.list_offers(query=query)
        out2 = shop.search_products(query)
        assert router.calls.call_count == 0
    for res in (out, out2):
        assert res["total"] == 0 and res["items"] == [] and "error" not in res
        assert "vuota" in res["note"] and "latte" in res["note"]


def test_empty_query_with_category_calls_api(shop):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=load_fixture("search_facet.json"))
        )
        out = shop.search_products("", category="Latte, Yogurt e Uova")
    assert route.call_count == 1 and "note" not in out


def test_list_offers_api_error_propagates(shop):
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(400, json={"code": "ECOM-999", "message": "query vuota"})
        )
        with pytest.raises(EsselungaError, match="query vuota"):
            shop.list_offers(offer_type="PREZZI CORTI", query="latte")


def test_get_product(shop):
    with respx.mock() as router:
        router.get(BASE + "displayable/detail/code/371021").mock(
            return_value=httpx.Response(200, json=load_fixture("product_detail.json"))
        )
        item = shop.get_product("371021")
    assert item["product_id"] == 5776216 and "Sale marino" in item["details"]


# --------------------------------------------------------------------- cart
def test_get_cart_prices_by_code_first_and_caches(client):
    now = [1000.0]
    shop = Shop(client, clock=lambda: now[0])
    with respx.mock(assert_all_called=False) as router:
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=3))
        )
        search = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload([SALT]))
        )
        detail = router.get(BASE + "displayable/detail/code/371021").mock(
            return_value=httpx.Response(200, json=load_fixture("product_detail.json"))
        )
        cart = shop.get_cart()
        assert detail.call_count == 1 and search.call_count == 0
        line = cart["items"][0]
        assert line["trolley_item_id"] == 333 and line["product_id"] == 5776216
        assert line["quantity"] == 3 and line["unit_price"] == 0.3
        assert line["line_total"] == 0.9 and line["price_per_unit"] == "0,30 € / kg"
        assert cart["estimated_total"] == 0.9
        assert cart["priced_items"] == 1 and cart["unpriced_items"] == 0
        assert cart["total_quantity"] == 3
        assert "stimati" in cart["note"]
        # cached
        shop.get_cart()
        assert detail.call_count == 1
        # TTL expiry -> looked up again
        now[0] += PRICE_TTL_SECONDS + 1
        shop.get_cart()
        assert detail.call_count == 2 and search.call_count == 0


def test_get_cart_falls_back_to_search_without_code(shop):
    trolley = trolley_with(qty=2)
    trolley["trolleyItems"][0]["productCode"] = None
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(return_value=httpx.Response(200, json=trolley))
        search = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload([SALT]))
        )
        cart = shop.get_cart()
    assert search.call_count == 1
    assert bodies(search)[0]["query"] == "Smart Sale marino alimentare fino 1000 g"
    assert cart["estimated_total"] == 0.6 and cart["items"][0]["code"] == "371021"


def test_get_cart_falls_back_to_search_when_detail_fails(shop):
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=2))
        )
        detail = router.get(BASE + "displayable/detail/code/371021").mock(
            return_value=httpx.Response(404, json={"code": "ECOM-404", "message": "nf"})
        )
        search = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload([SALT]))
        )
        cart = shop.get_cart()
    assert detail.call_count == 1 and search.call_count == 1
    assert cart["estimated_total"] == 0.6 and cart["priced_items"] == 1


def test_get_cart_unpriced_item(shop):
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=2))
        )
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload([]))
        )
        router.get(BASE + "displayable/detail/code/371021").mock(
            return_value=httpx.Response(404, json={"code": "ECOM-404", "message": "nf"})
        )
        cart = shop.get_cart()
    assert cart["unpriced_items"] == 1 and cart["priced_items"] == 0
    assert cart["items"][0]["line_total"] is None and cart["estimated_total"] == 0.0


def test_search_results_feed_price_cache(shop):
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=search_payload([SALT]))
        )
        shop.search_products("sale")
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=1))
        )
        cart = shop.get_cart()
        assert router.calls.call_count == 1  # only the trolley call
    assert cart["estimated_total"] == 0.3


def test_set_quantity_posts_and_returns_line(shop):
    with respx.mock() as router:
        post = router.post(BASE + "auth/trolley/item").mock(
            return_value=httpx.Response(
                200, json={"trolleyItemId": 333, "feedbackMessages": [{"message": "ok!"}]}
            )
        )
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=4))
        )
        out = shop.set_cart_quantity(5776216, 4)
    assert json.loads(post.calls.last.request.content)["quantity"] == 4
    assert out["line"]["quantity"] == 4 and out["cart_total_quantity"] == 4
    assert out["feedback"] == ["ok!"] and "warning" not in out


def test_set_quantity_warns_when_site_caps(shop):
    with respx.mock() as router:
        router.post(BASE + "auth/trolley/item").mock(
            return_value=httpx.Response(200, json={"trolleyItemId": 333, "feedbackMessages": []})
        )
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=10))
        )
        out = shop.set_cart_quantity(5776216, 12)
    assert "10" in out["warning"]


def test_set_quantity_zero_deletes_right_trolley_item(shop):
    with respx.mock(assert_all_called=False) as router:
        router.get(BASE + "auth/trolley").mock(
            side_effect=[
                httpx.Response(200, json=trolley_with(qty=2, item_id=4242)),
                httpx.Response(200, json=empty_trolley()),
            ]
        )
        delete = router.delete(BASE + "auth/trolley/item/4242").mock(
            return_value=httpx.Response(200)
        )
        post = router.post(BASE + "auth/trolley/item")
        out = shop.set_cart_quantity(5776216, 0)
    assert delete.call_count == 1 and post.call_count == 0
    assert out["removed"] is True and out["removed_quantity"] == 2
    assert out["cart_total_quantity"] == 0


def test_remove_not_in_cart_is_noop(shop):
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=trolley_with(qty=1))
        )
        out = shop.remove_from_cart(999)
        assert router.calls.call_count == 1  # no DELETE
    assert out["removed"] is False and "nessuna modifica" in out["message"]


@pytest.mark.parametrize(
    ("pid", "qty"), [(5776216, 21), (5776216, -1), (5776216, 1.5), (5776216, True), (0, 1)]
)
def test_quantity_validation_no_http(shop, pid, qty):
    with respx.mock(assert_all_called=False) as router:
        with pytest.raises(EsselungaError):
            shop.set_cart_quantity(pid, qty)
        assert router.calls.call_count == 0


def test_quantity_limit_configurable(make_settings, session_file):
    from esselunga_mcp.client import EsselungaClient

    shop = Shop(EsselungaClient(make_settings(session_file, max_qty_per_item=3)))
    with pytest.raises(EsselungaError, match="limite di sicurezza"):
        shop.set_cart_quantity(5776216, 4)
