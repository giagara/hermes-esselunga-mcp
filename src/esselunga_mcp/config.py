"""Settings from environment variables (plus an optional ``.env`` in CWD)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

VALID_NAVIGATIONS = ("drive", "supermercato")


def load_dotenv(path: str | Path = ".env") -> None:
    """Tiny ``.env`` parser: ``KEY=VALUE`` lines, ``#`` comments, optional quotes.

    Variables already present in the environment win over the file.
    """
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    session_file: Path = Path("session.json")
    navigation: str = "drive"
    max_qty_per_item: int = 20
    min_interval: float = 0.5
    timeout: float = 30.0

    @classmethod
    def from_env(cls, *, dotenv: bool = True) -> Settings:
        if dotenv:
            load_dotenv(Path.cwd() / ".env")
        navigation = os.environ.get("ESSELUNGA_NAVIGATION", "drive").strip().lower() or "drive"
        if navigation not in VALID_NAVIGATIONS:
            raise ValueError(
                f"ESSELUNGA_NAVIGATION must be one of {VALID_NAVIGATIONS}, got {navigation!r}"
            )
        max_qty = _int("ESSELUNGA_MAX_QTY_PER_ITEM", 20)
        if max_qty < 1:
            raise ValueError("ESSELUNGA_MAX_QTY_PER_ITEM must be >= 1")
        min_interval = max(0.0, _float("ESSELUNGA_MIN_INTERVAL", 0.5))
        session_file = Path(
            os.environ.get("ESSELUNGA_SESSION_FILE", "").strip() or "session.json"
        ).expanduser()
        return cls(
            session_file=session_file,
            navigation=navigation,
            max_qty_per_item=max_qty,
            min_interval=min_interval,
        )
