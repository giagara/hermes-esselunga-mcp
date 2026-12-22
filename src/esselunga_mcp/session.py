"""Session cookies: load/save the Cookie-Editor JSON export.

The human logs in once in a real browser (with "Ricordami") and exports the
cookies with the Cookie-Editor extension (JSON export = list of objects with
``domain, name, value, path, secure, session, expirationDate, ...``).
A dict ``{"cookies": [...]}`` is accepted too.

Cookie values are secrets: this module never logs or returns them.
"""

from __future__ import annotations

import json
import os
import tempfile
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
from typing import Any

from .errors import SessionFileError

XSRF_COOKIE = "XSRF-ECOM-TOKEN"
# Cookies that make up the short-lived web session; dropped before a renewal
# so the site hands out fresh ones (verified flow: only the persistent
# "remember me" cookies are needed).
SESSION_COOKIE_NAMES = frozenset({"JSESSIONID", XSRF_COOKIE})
# Persistent cookies that allow a captcha-free silent renewal.
REMEMBER_ME_COOKIES = ("rmbme-sso-x", "trusted_token", "gescliweb.sso.is-logged-user")


def _make_cookie(entry: dict[str, Any]) -> Cookie:
    name = str(entry["name"])
    value = str(entry.get("value", ""))
    domain = str(entry.get("domain") or "spesaonline.esselunga.it")
    host_only = bool(entry.get("hostOnly", not domain.startswith(".")))
    if host_only:
        domain = domain.lstrip(".")
    path = str(entry.get("path") or "/")
    is_session = bool(entry.get("session", False))
    expires_raw = entry.get("expirationDate")
    expires = None if is_session or expires_raw in (None, "") else int(float(expires_raw))
    rest: dict[str, Any] = {}
    if entry.get("httpOnly"):
        rest["HttpOnly"] = None
    if entry.get("sameSite"):
        rest["SameSite"] = str(entry["sameSite"])
    return Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain=domain,
        domain_specified=not host_only,
        domain_initial_dot=domain.startswith("."),
        path=path,
        path_specified=True,
        secure=bool(entry.get("secure", False)),
        expires=expires,
        discard=expires is None,
        comment=None,
        comment_url=None,
        rest=rest,
    )


def _cookie_to_entry(c: Cookie) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "domain": c.domain,
        "hostOnly": not c.domain_specified,
        "httpOnly": c.has_nonstandard_attr("HttpOnly") or c.has_nonstandard_attr("httponly"),
        "name": c.name,
        "path": c.path,
        "secure": bool(c.secure),
        "session": c.expires is None,
        "value": c.value or "",
    }
    same_site = c.get_nonstandard_attr("SameSite") or c.get_nonstandard_attr("samesite")
    if same_site:
        entry["sameSite"] = same_site
    if c.expires is not None:
        entry["expirationDate"] = c.expires
    return entry


def parse_cookie_export(data: Any) -> list[dict[str, Any]]:
    """Validate a Cookie-Editor export (list or ``{"cookies": [...]}``)."""
    if isinstance(data, dict) and isinstance(data.get("cookies"), list):
        data = data["cookies"]
    if not isinstance(data, list):
        raise SessionFileError(
            "Formato file di sessione non valido: atteso l'export JSON di Cookie-Editor "
            '(lista di cookie) oppure {"cookies": [...]}.'
        )
    entries = []
    for item in data:
        if isinstance(item, dict) and item.get("name"):
            entries.append(item)
    return entries


def load_cookie_jar(path: Path) -> CookieJar | None:
    """Load the session file into a CookieJar; ``None`` if the file is missing."""
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # Do not echo file content (it contains secrets).
        raise SessionFileError(
            f"Impossibile leggere il file di sessione ({type(exc).__name__})."
        ) from None
    jar = CookieJar()
    for entry in parse_cookie_export(raw):
        try:
            jar.set_cookie(_make_cookie(entry))
        except (KeyError, TypeError, ValueError):
            continue
    return jar


def jar_to_entries(jar: CookieJar) -> list[dict[str, Any]]:
    return [_cookie_to_entry(c) for c in jar]


def save_cookie_jar(jar: CookieJar, path: Path) -> None:
    """Atomically write the jar in Cookie-Editor format with mode 0600."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(jar_to_entries(jar), indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".session-", suffix=".tmp", dir=str(path.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def cookie_values(jar: CookieJar | None) -> list[str]:
    """All cookie values (used only for redaction)."""
    if jar is None:
        return []
    return [c.value for c in jar if c.value]


def find_cookie(jar: CookieJar, name: str) -> str | None:
    """Return the value of cookie ``name`` (most specific/last-set wins)."""
    value = None
    for c in jar:
        if c.name == name and c.value:
            value = c.value
    return value


def has_remember_me(jar: CookieJar | None) -> bool:
    if jar is None:
        return False
    names = {c.name for c in jar}
    return any(n in names for n in REMEMBER_ME_COOKIES)


def drop_session_cookies(jar: CookieJar) -> None:
    """Remove short-lived session cookies before a silent renewal."""
    for c in list(jar):
        if c.name in SESSION_COOKIE_NAMES:
            jar.clear(c.domain, c.path, c.name)
