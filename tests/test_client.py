import json
import os
import stat

import httpx
import pytest
import respx

from esselunga_mcp import client as client_mod
from esselunga_mcp.client import EsselungaClient, _looks_like_error
from esselunga_mcp.errors import (
    EsselungaAPIError,
    EsselungaError,
    ForbiddenEndpointError,
    SessionExpiredError,
)
from tests.conftest import (
    ACCOUNT_URL,
    ALL_SECRETS,
    BASE,
    LANDING_URL,
    LOGIN_URL,
    NEW_JSESSION,
    NEW_XSRF,
    SECRET_XSRF,
    cookie_editor_export,
    load_fixture,
)

FORBIDDEN = [
    ("POST", "auth/checkout"),
    ("GET", "auth/checkout/summary"),
    ("POST", "auth/checkout/confirm"),
    ("POST", "auth/order"),
    ("GET", "auth/orders"),
    ("POST", "auth/payment"),
    ("POST", "auth/payment/creditcard"),
    ("GET", "auth/profile"),
    ("POST", "auth/profile/address"),
    ("GET", "logout"),
    ("POST", "auth/logout"),
    ("GET", "auth/promotions/coupon"),
    ("POST", "auth/massiveAddToTrolley/add"),
    ("POST", "auth/trolley/delete_items"),
    ("DELETE", "auth/trolley"),
    ("GET", "search/facet"),
    ("DELETE", "search/facet"),
    ("GET", "displayable/detail/code/../../auth/checkout"),
    ("GET", "displayable/detail/code/123?x=auth/checkout"),
    ("DELETE", "auth/trolley/item/12/../../checkout"),
    ("POST", "https://evil.example/search/facet"),
    ("POST", "search/facet/../../auth/checkout"),
]


def renew_routes(router, *, set_xsrf=True):
    login = router.get(LOGIN_URL).mock(
        return_value=httpx.Response(302, headers={"Location": ACCOUNT_URL + "?app=spesaOnLine"})
    )
    account = router.get(url__startswith=ACCOUNT_URL).mock(
        return_value=httpx.Response(302, headers={"Location": LANDING_URL + "?esseiaOtp=abc"})
    )
    headers = [("Set-Cookie", f"JSESSIONID={NEW_JSESSION}; Path=/commerce; Secure; HttpOnly")]
    if set_xsrf:
        headers.append(("Set-Cookie", f"XSRF-ECOM-TOKEN={NEW_XSRF}; Path=/; Secure"))
    landing = router.get(url__startswith=LANDING_URL).mock(
        return_value=httpx.Response(200, headers=headers, text="<html></html>")
    )
    return login, account, landing


# ------------------------------------------------------------------ allow-list
@pytest.mark.parametrize(("method", "path"), FORBIDDEN)
def test_forbidden_endpoints_refused(client, method, path):
    with respx.mock(assert_all_called=False) as router:
        with pytest.raises(ForbiddenEndpointError):
            client._request(method, path)
        assert router.calls.call_count == 0


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "search/facet"),
        ("GET", "displayable/detail/code/371021"),
        ("GET", "auth/trolley"),
        ("POST", "auth/trolley/item"),
        ("DELETE", "auth/trolley/item/333"),
    ],
)
def test_allowed_endpoints(method, path):
    assert client_mod.is_allowed(method, path)


def test_allow_list_is_exactly_five_endpoints():
    assert len(client_mod.ALLOWED_ENDPOINTS) == 5


def test_invalid_product_code_rejected(client):
    with respx.mock(assert_all_called=False) as router:
        with pytest.raises(EsselungaError):
            client.product_detail("../auth/checkout")
        assert router.calls.call_count == 0


# --------------------------------------------------------------------- headers
def test_search_headers_and_body(client):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=load_fixture("search_facet.json"))
        )
        data = client.search(
            "latte", start=5, length=10, filters=[{"type": "MSF_PROMO", "ids": ["PREZZI CORTI"]}]
        )
    assert data["displayables"]["rowCount"] == 51
    req = route.calls.last.request
    assert req.headers["X-PAGE-PATH"] == "drive"
    assert "X-XSRF-TOKEN" not in req.headers
    assert req.headers["Accept"] == "application/json"
    assert req.headers["Content-Type"] == "application/json"
    assert "Chrome/" in req.headers["User-Agent"]
    assert json.loads(req.content) == {
        "query": "latte",
        "start": 5,
        "length": 10,
        "filters": [{"type": "MSF_PROMO", "ids": ["PREZZI CORTI"]}],
    }


def test_navigation_setting(make_settings, session_file):
    c = EsselungaClient(make_settings(session_file, navigation="supermercato"))
    with respx.mock() as router:
        route = router.get(BASE + "displayable/detail/code/371021").mock(
            return_value=httpx.Response(200, json=load_fixture("product_detail.json"))
        )
        c.product_detail("371021")
    assert route.calls.last.request.headers["X-PAGE-PATH"] == "supermercato"


def test_auth_headers(client):
    with respx.mock() as router:
        route = router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=load_fixture("trolley.json"))
        )
        data = client.get_trolley()
    assert data["totalQuantity"] == 1
    req = route.calls.last.request
    assert req.headers["X-XSRF-TOKEN"] == SECRET_XSRF
    assert "X-PAGE-PATH" not in req.headers
    assert "JSESSIONID=" in req.headers["Cookie"]


def test_set_item_qty_body(client):
    with respx.mock() as router:
        route = router.post(BASE + "auth/trolley/item").mock(
            return_value=httpx.Response(200, json={"trolleyItemId": 333, "feedbackMessages": []})
        )
        client.set_item_qty(5776216, 3)
    assert json.loads(route.calls.last.request.content) == {
        "productId": 5776216,
        "quantity": 3,
        "productIntervalId": None,
        "productAttributeIds": [],
        "productOrigin": None,
        "forced": False,
    }


@pytest.mark.parametrize("qty", [0, -1, 21, 2.5, True, "3"])
def test_set_item_qty_rejects_bad_quantities(client, qty):
    with respx.mock(assert_all_called=False) as router:
        with pytest.raises(EsselungaError):
            client.set_item_qty(5776216, qty)
        assert router.calls.call_count == 0


# --------------------------------------------------------------------- session
def test_anonymous_search_works_without_session_file(anon_client):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json=load_fixture("search_facet.json"))
        )
        anon_client.search("latte")
    assert "Cookie" not in route.calls.last.request.headers


def test_cart_without_session_file_gives_italian_error(anon_client):
    with respx.mock(assert_all_called=False) as router:
        with pytest.raises(SessionExpiredError) as exc:
            anon_client.get_trolley()
        assert router.calls.call_count == 0
    assert "Ricordami" in str(exc.value)


def test_401_renews_once_and_retries(client, session_file):
    with respx.mock() as router:
        trolley = router.get(BASE + "auth/trolley").mock(
            side_effect=[
                httpx.Response(401, json={"code": "ECOM-401", "message": "unauthorized"}),
                httpx.Response(200, json=load_fixture("trolley.json")),
            ]
        )
        login, account, landing = renew_routes(router)
        data = client.get_trolley()
    assert data["trolleyId"] == 111
    assert trolley.call_count == 2 and login.call_count == 1
    assert account.call_count == 1 and landing.call_count == 1
    # renewal requested with only the persistent cookies
    login_cookies = login.calls.last.request.headers.get("Cookie", "")
    assert "rmbme-sso-x=" in login_cookies and "JSESSIONID" not in login_cookies
    # retry uses the fresh token
    assert trolley.calls[0].request.headers["X-XSRF-TOKEN"] == SECRET_XSRF
    assert trolley.calls[1].request.headers["X-XSRF-TOKEN"] == NEW_XSRF
    assert NEW_JSESSION in trolley.calls[1].request.headers["Cookie"]
    # renewed jar persisted atomically with 0600
    assert stat.S_IMODE(os.stat(session_file).st_mode) == 0o600
    saved = {e["name"]: e["value"] for e in json.loads(session_file.read_text())}
    assert saved["XSRF-ECOM-TOKEN"] == NEW_XSRF and saved["JSESSIONID"] == NEW_JSESSION
    assert "rmbme-sso-x" in saved


def test_401_after_renew_raises_session_expired(client):
    with respx.mock() as router:
        trolley = router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(401, json={"code": "ECOM-401", "message": "no"})
        )
        login, _, _ = renew_routes(router)
        with pytest.raises(SessionExpiredError) as exc:
            client.get_trolley()
    assert trolley.call_count == 2 and login.call_count == 1
    assert "Ricordami" in str(exc.value)


def test_missing_xsrf_triggers_renew_first(make_settings, tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(cookie_editor_export(with_session_cookies=False)))
    c = EsselungaClient(make_settings(path))
    with respx.mock() as router:
        trolley = router.get(BASE + "auth/trolley").mock(
            return_value=httpx.Response(200, json=load_fixture("trolley.json"))
        )
        login, _, _ = renew_routes(router)
        c.get_trolley()
    assert login.call_count == 1 and trolley.call_count == 1
    assert trolley.calls.last.request.headers["X-XSRF-TOKEN"] == NEW_XSRF


def test_renew_then_401_does_not_renew_twice(make_settings, tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(cookie_editor_export(with_session_cookies=False)))
    c = EsselungaClient(make_settings(path))
    with respx.mock() as router:
        trolley = router.get(BASE + "auth/trolley").mock(return_value=httpx.Response(401))
        login, _, _ = renew_routes(router)
        with pytest.raises(SessionExpiredError):
            c.get_trolley()
    assert login.call_count == 1 and trolley.call_count == 1


def test_no_remember_me_cookie_no_renew(make_settings, tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(cookie_editor_export(with_remember=False)))
    c = EsselungaClient(make_settings(path))
    with respx.mock(assert_all_called=False) as router:
        router.get(BASE + "auth/trolley").mock(return_value=httpx.Response(401))
        login, _, _ = renew_routes(router)
        with pytest.raises(SessionExpiredError):
            c.get_trolley()
    assert login.call_count == 0


def test_renew_without_new_xsrf_fails(client):
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(return_value=httpx.Response(401))
        renew_routes(router, set_xsrf=False)
        with pytest.raises(SessionExpiredError):
            client.get_trolley()


def test_renew_refuses_redirect_outside_esselunga(client):
    with respx.mock(assert_all_called=False) as router:
        router.get(BASE + "auth/trolley").mock(return_value=httpx.Response(401))
        router.get(LOGIN_URL).mock(
            return_value=httpx.Response(302, headers={"Location": "https://evil.example/x"})
        )
        evil = router.get(url__startswith="https://evil.example").mock(
            return_value=httpx.Response(200)
        )
        with pytest.raises(SessionExpiredError):
            client.get_trolley()
    assert evil.call_count == 0


# ---------------------------------------------------------------------- errors
def test_api_error_is_parsed(anon_client):
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(
                500, json={"code": "ECOM-999", "message": "obbligatorio X-PAGE-PATH"}
            )
        )
        with pytest.raises(EsselungaAPIError) as exc:
            anon_client.search("latte")
    assert exc.value.code == "ECOM-999" and exc.value.status == 500
    assert "ECOM-999" in str(exc.value) and "X-PAGE-PATH" in str(exc.value)


def test_error_body_with_200_status(anon_client):
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json={"code": "ECOM-999", "message": "boom"})
        )
        with pytest.raises(EsselungaAPIError):
            anon_client.search("")


REAL_ERROR = {
    "code": "ECOM-500",
    "type": "ERROR",
    "message": "Si è verificato un errore",
    "redirectURL": None,
    "onConfirmURL": None,
    "onDenyURL": None,
    "feedbackURL": None,
    "rootCauseType": None,
    "entity": None,
    "errorId": "abc123",
    "checkoutStep": None,
    "callToAction": None,
}


def test_real_error_shape_with_200_status(anon_client):
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(return_value=httpx.Response(200, json=REAL_ERROR))
        with pytest.raises(EsselungaAPIError) as exc:
            anon_client.search("latte")
    assert exc.value.code == "ECOM-500"


@pytest.mark.parametrize(
    "data",
    [
        load_fixture("search_facet.json"),
        load_fixture("product_detail.json"),
        load_fixture("trolley.json"),
        {"code": "ECOM-1", "message": "ok", "displayables": {}},
        {"code": "ECOM-1", "message": "ok", "trolleyItems": []},
        {"code": "ECOM-1", "message": "ok", "trolleyItemId": 3},
        {"code": "371021", "message": "x"},
        {"code": "ECOM-1"},
    ],
)
def test_normal_payloads_not_errors(data):
    assert _looks_like_error(data) is False


def test_error_detection_shapes():
    assert _looks_like_error(REAL_ERROR) is True
    assert _looks_like_error({**REAL_ERROR, "trolleyItems": []}) is True  # errorId wins
    assert _looks_like_error({"code": "ECOM-999", "message": "boom"}) is True


def test_error_messages_are_redacted(client):
    echo = f"bad token {SECRET_XSRF} for session {ALL_SECRETS[2]} rmb {ALL_SECRETS[0]}"
    with respx.mock() as router:
        router.post(BASE + "auth/trolley/item").mock(
            return_value=httpx.Response(400, json={"code": "ECOM-1", "message": echo})
        )
        with pytest.raises(EsselungaAPIError) as exc:
            client.set_item_qty(1, 1)
    text = str(exc.value)
    assert "[REDACTED]" in text
    for secret in ALL_SECRETS:
        assert secret not in text


def test_network_error_is_redacted(client):
    with respx.mock() as router:
        router.get(BASE + "auth/trolley").mock(
            side_effect=httpx.ConnectError(f"failed with cookie {SECRET_XSRF}")
        )
        with pytest.raises(EsselungaError) as exc:
            client.get_trolley()
    assert SECRET_XSRF not in str(exc.value)


def test_timeout_message(anon_client):
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(EsselungaError, match="Timeout"):
            anon_client.search("latte")


def test_no_automatic_retry_on_server_error(anon_client):
    with respx.mock() as router:
        route = router.post(BASE + "search/facet").mock(return_value=httpx.Response(503))
        with pytest.raises(EsselungaAPIError):
            anon_client.search("latte")
    assert route.call_count == 1


# -------------------------------------------------------------------- throttle
def test_throttle_enforces_min_interval(make_settings):
    now = [100.0]
    sleeps = []

    def fake_sleep(s):
        sleeps.append(s)
        now[0] += s

    c = EsselungaClient(make_settings(min_interval=0.5), sleep=fake_sleep, clock=lambda: now[0])
    with respx.mock() as router:
        router.post(BASE + "search/facet").mock(
            return_value=httpx.Response(200, json={"displayables": {"entities": []}})
        )
        c.search("a")
        now[0] += 0.1
        c.search("b")
        now[0] += 2.0
        c.search("c")
    assert sleeps == [pytest.approx(0.4)]


def test_default_timeout_is_30s(anon_client):
    assert anon_client._http.timeout.read == 30.0
