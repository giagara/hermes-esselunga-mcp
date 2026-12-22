import asyncio
import json

import httpx
import respx

from esselunga_mcp import server
from esselunga_mcp.client import EsselungaClient
from esselunga_mcp.shop import Shop
from tests.conftest import ALL_SECRETS, BASE, SECRET_XSRF

EXPECTED_TOOLS = {
    "search_products",
    "list_offers",
    "get_product",
    "get_cart",
    "set_cart_quantity",
    "remove_from_cart",
}


def test_exactly_six_tools():
    tools = asyncio.run(server.mcp.list_tools())
    names = [t.name for t in tools]
    assert len(names) == 6 and set(names) == EXPECTED_TOOLS
    assert not any("checkout" in n or "pay" in n or "order" in n for n in names)


def test_server_name_and_instructions():
    assert server.mcp.name == "esselunga"
    text = server.mcp.instructions.lower()
    assert "checkout" in text and "payment" in text and "unsupported" in text


def test_tool_schema_types():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    props = tools["set_cart_quantity"].inputSchema["properties"]
    assert props["product_id"]["type"] == "integer" and props["quantity"]["type"] == "integer"
    assert set(tools["search_products"].inputSchema["required"]) == {"query"}


def test_tool_errors_become_redacted_dicts(make_settings, session_file):
    shop = Shop(EsselungaClient(make_settings(session_file)))
    server.set_shop_factory(lambda: shop)
    try:
        with respx.mock() as router:
            router.get(BASE + "auth/trolley").mock(
                return_value=httpx.Response(
                    500, json={"code": "ECOM-999", "message": f"token {SECRET_XSRF} invalid"}
                )
            )
            out = server.get_cart()
        assert set(out) == {"error"}
        for secret in ALL_SECRETS:
            assert secret not in json.dumps(out)
        # validation error, no HTTP
        out = server.set_cart_quantity(5776216, 999)
        assert "error" in out
    finally:
        server.set_shop_factory(None)


def test_cart_without_session_returns_italian_error(make_settings):
    server.set_shop_factory(lambda: Shop(EsselungaClient(make_settings())))
    try:
        with respx.mock(assert_all_called=False) as router:
            out = server.get_cart()
            assert router.calls.call_count == 0
        assert "Ricordami" in out["error"]
    finally:
        server.set_shop_factory(None)


def test_call_tool_through_mcp(make_settings):
    from tests.conftest import load_fixture

    server.set_shop_factory(lambda: Shop(EsselungaClient(make_settings())))
    try:
        with respx.mock() as router:
            router.post(BASE + "search/facet").mock(
                return_value=httpx.Response(200, json=load_fixture("search_facet.json"))
            )
            result = asyncio.run(
                server.mcp.call_tool("search_products", {"query": "latte", "limit": 5})
            )
        # FastMCP returns (content, structured) for dict-returning tools
        structured = result[1] if isinstance(result, tuple) else None
        if structured is not None:
            assert structured["total"] == 51
        content = result[0] if isinstance(result, tuple) else result
        assert "5426400" in content[0].text
    finally:
        server.set_shop_factory(None)
