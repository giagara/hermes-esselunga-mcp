import pytest

from esselunga_mcp.config import Settings, load_dotenv

KEYS = [
    "ESSELUNGA_SESSION_FILE",
    "ESSELUNGA_NAVIGATION",
    "ESSELUNGA_MAX_QTY_PER_ITEM",
    "ESSELUNGA_MIN_INTERVAL",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)


def test_defaults():
    s = Settings.from_env()
    assert s.navigation == "drive" and s.max_qty_per_item == 20
    assert s.min_interval == 0.5 and s.timeout == 30.0
    assert s.session_file.name == "session.json"


def test_dotenv_file_in_cwd(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(
        "# comment\nESSELUNGA_NAVIGATION=supermercato\n"
        "export ESSELUNGA_MAX_QTY_PER_ITEM='5'\nESSELUNGA_SESSION_FILE=\"/tmp/x s.json\"\n"
    )
    monkeypatch.setenv("ESSELUNGA_MIN_INTERVAL", "1.5")
    s = Settings.from_env()
    assert s.navigation == "supermercato" and s.max_qty_per_item == 5
    assert str(s.session_file) == "/tmp/x s.json" and s.min_interval == 1.5


def test_env_wins_over_dotenv(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("ESSELUNGA_NAVIGATION=supermercato\n")
    monkeypatch.setenv("ESSELUNGA_NAVIGATION", "drive")
    load_dotenv(tmp_path / ".env")
    assert Settings.from_env().navigation == "drive"


def test_invalid_values(monkeypatch):
    monkeypatch.setenv("ESSELUNGA_NAVIGATION", "checkout")
    with pytest.raises(ValueError):
        Settings.from_env()
    monkeypatch.setenv("ESSELUNGA_NAVIGATION", "drive")
    monkeypatch.setenv("ESSELUNGA_MAX_QTY_PER_ITEM", "abc")
    with pytest.raises(ValueError):
        Settings.from_env()
