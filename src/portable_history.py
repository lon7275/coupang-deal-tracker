"""Git-friendly 30-day history and last verified quotes for clean CI runners."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.models import HistoryPoint, PlatformQuote, WatchItem
from src.storage import PriceStorage

PORTABLE_HISTORY_VERSION = 1
DEFAULT_PORTABLE_HISTORY_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "price_history.json"
)
_QUOTE_FIELDS = (
    "sku_id",
    "platform",
    "status",
    "fetched_at",
    "url",
    "total_price",
    "packs",
    "in_stock",
    "verified",
    "rating",
    "review_count",
    "sales_rank",
    "expiry_date",
    "wow_total",
    "seller_type",
    "warranty_note",
    "raw_title",
    "error",
)


def load_portable_history(path: Path) -> dict[str, Any] | None:
    """Load a committed history snapshot, or None when the file is absent."""
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Portable history must be a JSON object: {path}")
    return raw


def hydrate_storage_from_snapshot(storage: PriceStorage, snapshot: dict[str, Any]) -> int:
    """Insert history points and last verified quotes from a portable snapshot."""
    inserted = 0
    history_by_sku = snapshot.get("historyBySku") or {}
    if isinstance(history_by_sku, dict):
        for sku_id, points in history_by_sku.items():
            if not isinstance(points, list):
                continue
            for pt in points:
                if not isinstance(pt, dict) or not pt.get("runDate"):
                    continue
                storage.save_history_point(str(sku_id), _history_point_from_dict(pt))
                inserted += 1

    for entry in snapshot.get("lastVerifiedQuotes") or []:
        quote, run_date = _quote_from_snapshot_entry(entry)
        if quote is None or not run_date:
            continue
        storage.save_quote(run_date, quote)
    return inserted


def snapshot_from_docs_data(docs_path: Path) -> dict[str, Any] | None:
    """Rebuild a portable snapshot from the public docs/data.json payload."""
    if not docs_path.is_file():
        return None
    raw = json.loads(docs_path.read_text(encoding="utf-8"))
    items = raw.get("items")
    if not isinstance(items, list):
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        items = (
            list(data.get("deals") or [])
            + list(data.get("reverse") or [])
            + list(data.get("claw") or [])
            + list(data.get("candidates") or [])
        )
    history_by_sku: dict[str, list[dict[str, Any]]] = {}
    last_verified: list[dict[str, Any]] = []
    summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else {}
    fallback_date = str(summary.get("run_date") or "")
    for item in items:
        if not isinstance(item, dict):
            continue
        sku_id = item.get("skuId") or item.get("sku_id")
        if not sku_id:
            continue
        points = [
            _normalize_history_dict(pt)
            for pt in (item.get("history") or [])
            if isinstance(pt, dict) and pt.get("runDate")
        ]
        if points:
            history_by_sku[str(sku_id)] = points[-30:]
        last_verified.extend(_verified_quotes_from_public_item(item, fallback_date))
    if not history_by_sku and not last_verified:
        return None
    return {
        "version": PORTABLE_HISTORY_VERSION,
        "updatedAt": summary.get("run_timestamp") or fallback_date,
        "historyBySku": history_by_sku,
        "lastVerifiedQuotes": last_verified,
    }


def snapshot_from_golden(
    golden_path: Path, items: list[WatchItem]
) -> dict[str, Any] | None:
    """Rebuild history from the 2026-12-19 golden sample, matching SKUs by title."""
    if not golden_path.is_file():
        return None
    raw = json.loads(golden_path.read_text(encoding="utf-8")).get("data", {})
    golden_flat = (
        list(raw.get("deals") or [])
        + list(raw.get("reverse") or [])
        + list(raw.get("claw") or [])
        + list(raw.get("candidates") or [])
    )
    by_title = {item.title: item for item in items}
    history_by_sku: dict[str, list[dict[str, Any]]] = {}
    last_verified: list[dict[str, Any]] = []
    for idx, golden_item in enumerate(golden_flat):
        if not isinstance(golden_item, dict):
            continue
        watch = by_title.get(golden_item.get("title"))
        if watch is None and idx < len(items):
            watch = items[idx]
        if watch is None:
            continue
        points = [
            _normalize_history_dict(pt)
            for pt in (golden_item.get("history") or [])
            if isinstance(pt, dict) and pt.get("runDate")
        ]
        if points:
            history_by_sku[watch.sku_id] = points[-30:]
        last_verified.extend(
            _verified_quotes_from_golden_item(watch, golden_item, "2026-12-19")
        )
    if not history_by_sku:
        return None
    return {
        "version": PORTABLE_HISTORY_VERSION,
        "updatedAt": "2026-12-19 10:18",
        "historyBySku": history_by_sku,
        "lastVerifiedQuotes": last_verified,
    }


def write_portable_history(
    path: Path,
    storage: PriceStorage,
    *,
    updated_at: str,
    limit: int = 30,
) -> dict[str, Any]:
    """Write the current SQLite history and last verified quotes to JSON."""
    snapshot = {
        "version": PORTABLE_HISTORY_VERSION,
        "updatedAt": updated_at,
        "historyBySku": storage.export_history_by_sku(limit=limit),
        "lastVerifiedQuotes": storage.get_last_verified_quotes(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return snapshot


def restore_history_if_needed(
    storage: PriceStorage,
    *,
    portable_path: Path,
    docs_json_path: Path,
    golden_path: Path,
    items: list[WatchItem],
) -> tuple[int, str | None]:
    """Load git-friendly history into an empty SQLite store.

    Preference order: committed price_history.json, docs/data.json, golden snapshot.
    Returns (inserted_history_points, source_name).
    """
    if storage.has_history():
        return 0, None

    snapshot = load_portable_history(portable_path)
    source = "price_history.json" if snapshot else None
    if snapshot is None:
        snapshot = snapshot_from_docs_data(docs_json_path)
        source = "docs/data.json" if snapshot else None
    if snapshot is None:
        snapshot = snapshot_from_golden(golden_path, items)
        source = "golden_snapshot.json" if snapshot else None
    if snapshot is None:
        return 0, None
    return hydrate_storage_from_snapshot(storage, snapshot), source


def _history_point_from_dict(pt: dict[str, Any]) -> HistoryPoint:
    return HistoryPoint(
        runDate=str(pt["runDate"]),
        coupangPer=pt.get("coupangPer"),
        momoPer=pt.get("momoPer"),
        pchomePer=pt.get("pchomePer"),
        refPer=pt.get("refPer"),
        discountPct=pt.get("discountPct"),
        verified=bool(pt.get("verified", False)),
    )


def _normalize_history_dict(pt: dict[str, Any]) -> dict[str, Any]:
    return _history_point_from_dict(pt).to_dict()


def _quote_from_snapshot_entry(
    entry: Any,
) -> tuple[PlatformQuote | None, str | None]:
    if not isinstance(entry, dict):
        return None, None
    run_date = entry.get("runDate") or str(entry.get("fetched_at") or "")[:10]
    payload = {k: entry.get(k) for k in _QUOTE_FIELDS}
    if not payload.get("sku_id") or not payload.get("platform"):
        return None, None
    payload.setdefault("status", "ok")
    payload.setdefault("fetched_at", f"{run_date}T00:00:00+08:00" if run_date else "")
    payload["verified"] = bool(payload.get("verified", True))
    try:
        quote = PlatformQuote.from_dict(payload)
    except TypeError:
        return None, None
    return quote, str(run_date) if run_date else None


def _verified_quotes_from_public_item(
    item: dict[str, Any], fallback_date: str
) -> list[dict[str, Any]]:
    sku_id = str(item.get("skuId") or item.get("sku_id") or "")
    quotes: list[dict[str, Any]] = []
    coupang_verified = bool(item.get("coupangLive")) or item.get("coupangSourceKind") in {
        "live",
        "history_verified",
    }
    if coupang_verified and item.get("coupangTotal") is not None:
        quotes.append(
            _public_quote(
                sku_id=sku_id,
                platform="coupang",
                run_date=str(item.get("coupangRefDate") or fallback_date),
                total=item.get("coupangTotal"),
                packs=item.get("coupangPacks") or 1,
                url=item.get("coupangUrl"),
                title=item.get("title"),
            )
        )
    for platform, live_key, total_key, packs_key, url_key, title_key in (
        ("pchome", "pchomeLive", "pchomeTotal", "pchomePacks", "pchomeUrl", "marketTitle"),
        ("momo", "momoLive", "momoTotal", "momoPacks", "momoUrl", None),
        ("apple", "appleLive", "applePer", None, "appleUrl", None),
    ):
        if not item.get(live_key) or item.get(total_key) is None:
            continue
        quotes.append(
            _public_quote(
                sku_id=sku_id,
                platform=platform,
                run_date=fallback_date,
                total=item.get(total_key),
                packs=1 if packs_key is None else (item.get(packs_key) or 1),
                url=item.get(url_key),
                title=item.get(title_key) if title_key else None,
            )
        )
    return quotes


def _verified_quotes_from_golden_item(
    watch: WatchItem, golden_item: dict[str, Any], fallback_date: str
) -> list[dict[str, Any]]:
    quotes: list[dict[str, Any]] = []
    for platform, total_key, packs_key, url_key, verified_key, verified_at_key in (
        ("coupang", "coupangTotal", "coupangPacks", "coupangUrl", "coupangVerified", "coupangVerifiedAt"),
        ("momo", "momoTotal", "momoPacks", "momoUrl", "momoVerified", "momoVerifiedAt"),
        ("pchome", "pchomeTotal", "pchomePacks", "pchomeUrl", "pchomeVerified", "pchomeVerifiedAt"),
    ):
        if not golden_item.get(verified_key) or golden_item.get(total_key) is None:
            continue
        verified_at = golden_item.get(verified_at_key) or fallback_date
        quotes.append(
            _public_quote(
                sku_id=watch.sku_id,
                platform=platform,
                run_date=str(verified_at)[:10],
                total=golden_item.get(total_key),
                packs=golden_item.get(packs_key) or 1,
                url=golden_item.get(url_key),
                title=golden_item.get("title"),
                fetched_at=str(verified_at),
            )
        )
    if golden_item.get("appleOfficialTotal") is not None:
        quotes.append(
            _public_quote(
                sku_id=watch.sku_id,
                platform="apple",
                run_date=fallback_date,
                total=golden_item.get("appleOfficialTotal"),
                packs=1,
                url=golden_item.get("appleOfficialUrl"),
                title=golden_item.get("title"),
            )
        )
    return quotes


def _public_quote(
    *,
    sku_id: str,
    platform: str,
    run_date: str,
    total: Any,
    packs: Any,
    url: Any,
    title: Any,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    stamp = fetched_at or (f"{run_date}T00:00:00+08:00" if run_date else "")
    return {
        "runDate": run_date,
        "sku_id": sku_id,
        "platform": platform,
        "status": "ok",
        "fetched_at": stamp,
        "url": url,
        "total_price": total,
        "packs": packs,
        "in_stock": True,
        "verified": True,
        "rating": None,
        "review_count": None,
        "sales_rank": None,
        "expiry_date": None,
        "wow_total": None,
        "seller_type": None,
        "warranty_note": None,
        "raw_title": title,
        "error": None,
    }
