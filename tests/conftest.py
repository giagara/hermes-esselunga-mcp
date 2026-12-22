from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from esselunga_mcp.client import EsselungaClient
from esselunga_mcp.config import Settings
from esselunga_mcp.shop import Shop

FIXTURES = Path(__file__).parent / "fixtures"

BASE = "https://spesaonline.esselunga.it/commerce/resources/"
LOGIN_URL = "https://spesaonline.esselunga.it/commerce/login/spesaonline"
ACCOUNT_URL = "https://account.esselunga.it/area-utenti/applicationCheck"
LANDING_URL = "https://spesaonline.esselunga.it/commerce/nav/drive"

# Fake secrets (long enough to be redacted, unique so leaks are detectable).
SECRET_REMEMBER = "rmbme-SECRET-0123456789abcdef"
SECRET_TRUSTED = "trusted-SECRET-abcdef0123456789"
SECRET_JSESSION = "jsession-OLD-SECRET-99999"
SECRET_XSRF = "xsrf-OLD-SECRET-77777"
NEW_JSESSION = "jsession-NEW-SECRET-11111"
NEW_XSRF = "xsrf-NEW-SECRET-22222"
ALL_SECRETS = [
    SECRET_REMEMBER,
    SECRET_TRUSTED,
    SECRET_JSESSION,
    SECRET_XSRF,
    NEW_JSESSION,
    NEW_XSRF,
]


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def cookie_editor_export(*, with_session_cookies: bool = True, with_remember: bool = True):
    cookies = []
    if with_remember:
        cookies += [
            {
                "domain": ".esselunga.it",
                "expirationDate": 1805000000.5,
                "hostOnly": False,
                "httpOnly": True,
                "name": "rmbme-sso-x",
                "path": "/",
                "sameSite": "no_restriction",
                "secure": True,
                "session": False,
                "storeId": "0",
                "value": SECRET_REMEMBER,
            },
            {
                "domain": ".esselunga.it",
                "expirationDate": 1805000000,
                "hostOnly": False,
                "httpOnly": True,
                "name": "trusted_token",
                "path": "/",
                "secure": True,
                "session": False,
                "value": SECRET_TRUSTED,
            },
            {
                "domain": ".esselunga.it",
                "expirationDate": 1805000000,
                "hostOnly": False,
                "httpOnly": False,
                "name": "gescliweb.sso.is-logged-user",
                "path": "/",
                "secure": True,
                "session": False,
                "value": "true",
            },
        ]
    if with_session_cookies:
        cookies += [
            {
                "domain": "spesaonline.esselunga.it",
                "hostOnly": True,
                "httpOnly": True,
                "name": "JSESSIONID",
                "path": "/commerce",
                "secure": True,
                "session": True,
                "value": SECRET_JSESSION,
            },
            {
                "domain": "spesaonline.esselunga.it",
                "hostOnly": True,
                "httpOnly": False,
                "name": "XSRF-ECOM-TOKEN",
                "path": "/",
                "secure": True,
                "session": True,
                "value": SECRET_XSRF,
            },
        ]
    return cookies


@pytest.fixture
def session_file(tmp_path: Path) -> Path:
    path = tmp_path / "session.json"
    path.write_text(json.dumps(cookie_editor_export()), encoding="utf-8")
    return path


@pytest.fixture
def make_settings(tmp_path: Path):
    def _make(session_file: Path | None = None, **kw) -> Settings:
        params = {
            "session_file": session_file or (tmp_path / "missing-session.json"),
            "navigation": "drive",
            "max_qty_per_item": 20,
            "min_interval": 0.0,
        }
        params.update(kw)
        return Settings(**params)

    return _make


@pytest.fixture
def client(make_settings, session_file):
    c = EsselungaClient(make_settings(session_file))
    yield c
    c.close()


@pytest.fixture
def anon_client(make_settings):
    c = EsselungaClient(make_settings())
    yield c
    c.close()


@pytest.fixture
def shop(client):
    return Shop(client)


def search_payload(entities=None, *, promo_ids=(), base="search_facet.json"):
    data = copy.deepcopy(load_fixture(base))
    if entities is not None:
        data["displayables"]["entities"] = entities
        data["displayables"]["rowCount"] = len(entities)
    for manager in data["filterManagers"]:
        for flt in manager["filterList"]:
            if flt["type"] == "MSF_PROMO":
                flt["items"] = [{"id": p, "label": p, "count": 3} for p in promo_ids]
    return data
