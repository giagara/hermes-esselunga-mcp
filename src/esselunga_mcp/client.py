"""Low-level HTTP client for the Esselunga Spesa Online internal JSON API.

Safety: every API call goes through :meth:`EsselungaClient._request`, which
refuses any (method, path) not in :data:`ALLOWED_ENDPOINTS`. Checkout,
payment, orders, profile, coupons, logout... are therefore impossible by
construction. The only other request ever made is the silent session renewal
(GET of :data:`LOGIN_RENEW_URL`, following redirects within ``esselunga.it``).
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from http.cookiejar import CookieJar
from typing import Any

import httpx

from . import session as sess
from .config import Settings
from .errors import (
    EsselungaAPIError,
    EsselungaError,
    ForbiddenEndpointError,
    SessionExpiredError,
    redact,
)

log = logging.getLogger(__name__)

BASE_URL = "https://spesaonline.esselunga.it/commerce/resources/"
LOGIN_RENEW_URL = "https://spesaonline.esselunga.it/commerce/login/spesaonline"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
MAX_REDIRECTS = 10

# The ONLY endpoints this client may call: (HTTP method, full-match regex on
# the path relative to BASE_URL).
ALLOWED_ENDPOINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("POST", re.compile(r"search/facet")),
    ("GET", re.compile(r"displayable/detail/code/[A-Za-z0-9_-]{1,40}")),
    ("GET", re.compile(r"auth/trolley")),
    ("POST", re.compile(r"auth/trolley/item")),
    ("DELETE", re.compile(r"auth/trolley/item/[0-9]{1,20}")),
)

_CODE_RE = re.compile(r"[A-Za-z0-9_-]{1,40}")


def is_allowed(method: str, path: str) -> bool:
    method = method.upper()
    return any(m == method and rx.fullmatch(path) for m, rx in ALLOWED_ENDPOINTS)


def _is_esselunga_https(url: httpx.URL) -> bool:
    host = (url.host or "").lower()
    return url.scheme == "https" and (host == "esselunga.it" or host.endswith(".esselunga.it"))


class EsselungaClient:
    """Synchronous, throttled, allow-listed client."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self._session_loaded = False
        self._has_session_file = False
        self._http = httpx.Client(
            base_url=BASE_URL,
            timeout=settings.timeout,
            transport=transport,
            follow_redirects=False,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Accept-Language": "it-IT,it;q=0.9",
            },
        )

    # ------------------------------------------------------------------ utils
    @property
    def jar(self) -> CookieJar:
        return self._http.cookies.jar

    def close(self) -> None:
        self._http.close()

    def _secrets(self) -> list[str]:
        return sess.cookie_values(self.jar)

    def _redact(self, text: str) -> str:
        return redact(text, self._secrets())

    def _throttle(self) -> None:
        interval = self.settings.min_interval
        now = self._clock()
        if self._last_request_at is not None and interval > 0:
            wait = interval - (now - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
                now = self._clock()
        self._last_request_at = now

    def _ensure_session_loaded(self) -> None:
        if self._session_loaded:
            return
        self._session_loaded = True
        loaded = sess.load_cookie_jar(self.settings.session_file)
        if loaded is None:
            log.info("No session file: anonymous mode (search only).")
            return
        self._has_session_file = True
        for cookie in loaded:
            self.jar.set_cookie(cookie)

    @property
    def has_session(self) -> bool:
        self._ensure_session_loaded()
        return self._has_session_file

    def _send(self, request: httpx.Request) -> httpx.Response:
        self._throttle()
        try:
            return self._http.send(request)
        except httpx.TimeoutException:
            raise EsselungaError("Timeout contattando Esselunga, riprova più tardi.") from None
        except httpx.HTTPError as exc:
            raise EsselungaError(
                self._redact(f"Errore di rete contattando Esselunga ({type(exc).__name__}).")
            ) from None

    # --------------------------------------------------------------- renewal
    def renew_session(self) -> None:
        """Silent renewal via the "remember me" cookies (no captcha, no password)."""
        self._ensure_session_loaded()
        if not sess.has_remember_me(self.jar):
            raise SessionExpiredError()
        sess.drop_session_cookies(self.jar)
        url = httpx.URL(LOGIN_RENEW_URL)
        for _ in range(MAX_REDIRECTS + 1):
            if not _is_esselunga_https(url):
                raise SessionExpiredError()
            request = self._http.build_request(
                "GET", url, headers={"Accept": "text/html,application/xhtml+xml,*/*"}
            )
            response = self._send(request)
            response.close()
            if response.is_redirect and "location" in response.headers:
                url = response.url.join(response.headers["location"])
                continue
            break
        else:
            raise SessionExpiredError()
        if not sess.find_cookie(self.jar, sess.XSRF_COOKIE):
            raise SessionExpiredError()
        log.info("Esselunga session renewed.")
        try:
            sess.save_cookie_jar(self.jar, self.settings.session_file)
        except OSError as exc:  # renewal still usable in-process
            log.warning("Could not persist renewed session (%s).", type(exc).__name__)

    # ---------------------------------------------------------------- request
    def _build(self, method: str, path: str, json_body: Any, is_auth: bool) -> httpx.Request:
        headers = {}
        if json_body is not None:
            headers["Content-Type"] = "application/json"
        if is_auth:
            token = sess.find_cookie(self.jar, sess.XSRF_COOKIE)
            if token:
                headers["X-XSRF-TOKEN"] = token
        else:
            headers["X-PAGE-PATH"] = self.settings.navigation
        return self._http.build_request(method, path, json=json_body, headers=headers)

    def _request(self, method: str, path: str, *, json_body: Any = None) -> Any:
        """The single gate to the API. Refuses anything outside the allow-list."""
        method = method.upper()
        if not is_allowed(method, path):
            raise ForbiddenEndpointError(
                f"Endpoint non consentito: {method} {path!r}. Questo server non supporta "
                "checkout, pagamento, ordini, profilo, coupon o logout."
            )
        self._ensure_session_loaded()
        is_auth = path.startswith("auth/")
        renewed = False
        if is_auth:
            if not self._has_session_file:
                raise SessionExpiredError()
            if not sess.find_cookie(self.jar, sess.XSRF_COOKIE):
                self.renew_session()
                renewed = True

        response = self._send(self._build(method, path, json_body, is_auth))
        if is_auth and response.status_code in (401, 403):
            if renewed:
                raise SessionExpiredError()
            self.renew_session()
            response = self._send(self._build(method, path, json_body, is_auth))
            if response.status_code in (401, 403):
                raise SessionExpiredError()
        return self._parse(response)

    def _parse(self, response: httpx.Response) -> Any:
        data: Any = None
        if response.content:
            try:
                data = response.json()
            except ValueError:
                data = None
        if response.is_success:
            if isinstance(data, dict) and _looks_like_error(data):
                raise self._api_error(response.status_code, data)
            return data
        raise self._api_error(response.status_code, data if isinstance(data, dict) else None)

    def _api_error(self, status: int, data: dict[str, Any] | None) -> EsselungaAPIError:
        code = str(data.get("code")) if data and data.get("code") else None
        message = str(data.get("message")) if data and data.get("message") else None
        text = f"Errore Esselunga (HTTP {status}"
        text += f", {code})" if code else ")"
        if message:
            text += f": {message[:300]}"
        return EsselungaAPIError(self._redact(text), status=status, code=code)

    # ----------------------------------------------------------------- API
    def search(
        self,
        query: str,
        *,
        start: int = 0,
        length: int = 20,
        filters: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        body = {"query": query, "start": start, "length": length, "filters": filters or []}
        return self._request("POST", "search/facet", json_body=body) or {}

    def product_detail(self, code: str) -> dict[str, Any]:
        code = str(code).strip()
        if not _CODE_RE.fullmatch(code):
            raise EsselungaError(f"Codice prodotto non valido: {code[:40]!r}")
        return self._request("GET", f"displayable/detail/code/{code}") or {}

    def get_trolley(self) -> dict[str, Any]:
        return self._request("GET", "auth/trolley") or {}

    def set_item_qty(self, product_id: int, quantity: int) -> dict[str, Any]:
        """SET (not add) the quantity of a product in the cart. quantity >= 1."""
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
            raise EsselungaError("La quantità deve essere un intero >= 1 (usa delete per 0).")
        if quantity > self.settings.max_qty_per_item:
            raise EsselungaError(
                f"Quantità {quantity} oltre il limite di sicurezza "
                f"({self.settings.max_qty_per_item} per prodotto)."
            )
        if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id <= 0:
            raise EsselungaError("product_id non valido.")
        body = {
            "productId": product_id,
            "quantity": quantity,
            "productIntervalId": None,
            "productAttributeIds": [],
            "productOrigin": None,
            "forced": False,
        }
        return self._request("POST", "auth/trolley/item", json_body=body) or {}

    def delete_item(self, trolley_item_id: int) -> None:
        if (
            isinstance(trolley_item_id, bool)
            or not isinstance(trolley_item_id, int)
            or trolley_item_id <= 0
        ):
            raise EsselungaError("trolley_item_id non valido.")
        self._request("DELETE", f"auth/trolley/item/{trolley_item_id}")


def _looks_like_error(data: dict[str, Any]) -> bool:
    """Error body served with HTTP 200 (real ones carry ~12 keys incl. errorId)."""
    code = data.get("code")
    if not (isinstance(code, str) and code.startswith("ECOM-") and "message" in data):
        return False
    if "errorId" in data:
        return True
    return not any(k in data for k in ("displayables", "trolleyItems", "trolleyItemId"))
