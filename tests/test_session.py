import json
import os
import stat

import pytest

from esselunga_mcp import session as sess
from esselunga_mcp.errors import SessionFileError
from tests.conftest import SECRET_REMEMBER, SECRET_XSRF, cookie_editor_export


def test_load_list_format(session_file):
    jar = sess.load_cookie_jar(session_file)
    names = {c.name for c in jar}
    assert {"rmbme-sso-x", "trusted_token", "JSESSIONID", "XSRF-ECOM-TOKEN"} <= names
    assert sess.find_cookie(jar, "XSRF-ECOM-TOKEN") == SECRET_XSRF
    assert sess.has_remember_me(jar)
    remember = next(c for c in jar if c.name == "rmbme-sso-x")
    assert remember.domain == ".esselunga.it" and remember.expires == 1805000000
    jsession = next(c for c in jar if c.name == "JSESSIONID")
    assert jsession.expires is None and jsession.path == "/commerce"


def test_load_dict_format(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"cookies": cookie_editor_export()}))
    jar = sess.load_cookie_jar(path)
    assert sess.find_cookie(jar, "rmbme-sso-x") == SECRET_REMEMBER


def test_missing_file_returns_none(tmp_path):
    assert sess.load_cookie_jar(tmp_path / "nope.json") is None


def test_malformed_file_does_not_echo_content(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{not json " + SECRET_REMEMBER)
    with pytest.raises(SessionFileError) as exc:
        sess.load_cookie_jar(path)
    assert SECRET_REMEMBER not in str(exc.value)
    path.write_text(json.dumps({"foo": SECRET_REMEMBER}))
    with pytest.raises(SessionFileError) as exc:
        sess.load_cookie_jar(path)
    assert SECRET_REMEMBER not in str(exc.value)


def test_save_roundtrip_atomic_0600(session_file, tmp_path):
    jar = sess.load_cookie_jar(session_file)
    out = tmp_path / "sub" / "saved.json"
    sess.save_cookie_jar(jar, out)
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o600
    # no temp file left behind
    assert [p.name for p in out.parent.iterdir()] == ["saved.json"]
    entries = json.loads(out.read_text())
    assert isinstance(entries, list)
    by_name = {e["name"]: e for e in entries}
    assert by_name["rmbme-sso-x"]["value"] == SECRET_REMEMBER
    assert by_name["rmbme-sso-x"]["session"] is False
    assert by_name["rmbme-sso-x"]["expirationDate"] == 1805000000
    assert by_name["rmbme-sso-x"]["httpOnly"] is True
    assert by_name["rmbme-sso-x"]["hostOnly"] is False
    assert by_name["JSESSIONID"]["session"] is True
    assert "expirationDate" not in by_name["JSESSIONID"]
    assert by_name["JSESSIONID"]["hostOnly"] is True
    # reload gives the same cookies
    jar2 = sess.load_cookie_jar(out)
    assert sorted((c.domain, c.name, c.path, c.value) for c in jar) == sorted(
        (c.domain, c.name, c.path, c.value) for c in jar2
    )


def test_save_overwrites_existing_with_0600(session_file):
    os.chmod(session_file, 0o644)
    jar = sess.load_cookie_jar(session_file)
    sess.save_cookie_jar(jar, session_file)
    assert stat.S_IMODE(os.stat(session_file).st_mode) == 0o600


def test_drop_session_cookies(session_file):
    jar = sess.load_cookie_jar(session_file)
    sess.drop_session_cookies(jar)
    names = {c.name for c in jar}
    assert "JSESSIONID" not in names and "XSRF-ECOM-TOKEN" not in names
    assert "rmbme-sso-x" in names
