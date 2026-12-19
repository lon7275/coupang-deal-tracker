"""Loader for config/watchlist.json."""

from __future__ import annotations

import json
from pathlib import Path

from src.models import WatchItem

DEFAULT_WATCHLIST_PATH = Path(__file__).resolve().parent.parent / "config" / "watchlist.json"


def load_watchlist(path: str | Path = DEFAULT_WATCHLIST_PATH) -> list[WatchItem]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    items = raw.get("items", [])
    return [WatchItem.from_dict(entry) for entry in items]


def load_watchlist_config(path: str | Path = DEFAULT_WATCHLIST_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))
