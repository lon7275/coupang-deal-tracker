"""Load and export manually verified platform quotes."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import Any

from src.fetchers import now_taipei_iso
from src.models import PlatformName, PlatformQuote, WatchItem

_REQUIRED_FIELDS = ("sku_id", "platform", "total_price", "in_stock", "verified")
_QUOTE_FIELD_NAMES = frozenset(f.name for f in fields(PlatformQuote))


def load_manual_quotes(path: Path) -> list[PlatformQuote]:
    raw_text = path.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    entries: list[dict[str, Any]]
    if isinstance(data, list):
        entries = data
    elif isinstance(data, dict) and isinstance(data.get("quotes"), list):
        entries = data["quotes"]
    else:
        raise ValueError("Manual quotes JSON must be a list or {\"quotes\": [...]}")

    quotes: list[PlatformQuote] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"Entry {idx} is not an object")
        _validate_manual_entry(entry, idx)
        payload = _quote_payload_from_entry(entry)
        quotes.append(PlatformQuote.from_dict(payload))
    return quotes


def export_manual_template(items: list[WatchItem], path: Path) -> None:
    templates: list[dict[str, Any]] = []
    for item in items:
        for platform, url in (
            ("coupang", item.coupang_url),
            ("momo", item.momo_url),
            ("pchome", item.pchome_url),
        ):
            if not url:
                continue
            packs = 1
            if platform == "coupang":
                packs = item.coupang_packs or 1
            elif platform == "momo":
                packs = item.momo_packs or 1
            elif platform == "pchome":
                packs = item.pchome_packs or 1
            templates.append(
                {
                    "sku_id": item.sku_id,
                    "platform": platform,
                    "status": "ok",
                    "fetched_at": "",
                    "url": url,
                    "total_price": None,
                    "packs": packs,
                    "in_stock": True,
                    "verified": True,
                    "rating": None,
                    "review_count": None,
                    "wow_total": None,
                    "seller_type": None,
                    "raw_title": item.title,
                    "error": None,
                    "note": "Fill after manual browser verification",
                }
            )

    doc = {
        "description": "Manually verified quotes override blocked/error/skipped live fetches.",
        "quotes": templates,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _quote_payload_from_entry(entry: dict[str, Any]) -> dict[str, Any]:
    payload = {k: v for k, v in entry.items() if k in _QUOTE_FIELD_NAMES}
    payload.setdefault("status", "ok" if entry.get("in_stock") else "oos")
    payload.setdefault("fetched_at", now_taipei_iso())
    return payload


def _validate_manual_entry(entry: dict[str, Any], idx: int) -> None:
    for field in _REQUIRED_FIELDS:
        if field not in entry:
            raise ValueError(f"Entry {idx} missing required field: {field}")
    platform = entry["platform"]
    valid: tuple[PlatformName, ...] = ("coupang", "momo", "pchome", "apple")
    if platform not in valid:
        raise ValueError(f"Entry {idx} invalid platform: {platform}")
    if not isinstance(entry["verified"], bool):
        raise ValueError(f"Entry {idx} verified must be boolean")
    if entry["total_price"] is not None and not isinstance(
        entry["total_price"], (int, float)
    ):
        raise ValueError(f"Entry {idx} total_price must be numeric or null")