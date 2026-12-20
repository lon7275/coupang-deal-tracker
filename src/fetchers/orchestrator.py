"""Coordinate multi-platform fetches with optional manual overrides."""

from __future__ import annotations

import time
from pathlib import Path

import requests

from src.fetchers import now_taipei_iso
from src.fetchers.apple import AppleOfficialFetcher
from src.fetchers.coupang import CoupangFetcher
from src.fetchers.manual_import import load_manual_quotes
from src.fetchers.momo import MomoFetcher
from src.fetchers.pchome import PChomeFetcher
from src.fetchers.pchome_search import PChomeSearchFetcher
from src.models import PlatformName, PlatformQuote, WatchItem

_PLATFORM_ORDER: tuple[PlatformName, ...] = ("coupang", "momo", "pchome", "apple")
_OVERRIDE_STATUSES = frozenset({"blocked", "error", "skipped"})


def pchome_quote_has_usable_price(quote: PlatformQuote) -> bool:
    """True when the locked PChome SKU returned a regular selling price."""
    return quote.total_price is not None and float(quote.total_price) > 0


def should_fallback_pchome_search(item: WatchItem, quote: PlatformQuote) -> bool:
    """Search only when the locked URL is missing, gone, or has no usable price.

    Qty 0 with a regular price is not a reason to replace the locked SKU.
    """
    if pchome_quote_has_usable_price(quote) and quote.status in ("ok", "oos"):
        return False
    if not item.pchome_url or quote.status in ("skipped", "not_found"):
        return True
    return not pchome_quote_has_usable_price(quote)


def fetch_all_quotes(
    items: list[WatchItem],
    target_sku_ids: set[str] | None = None,
    manual_quotes_path: Path | None = None,
    delay_seconds: float = 0.3,
    timeout: float = 12.0,
    session: requests.Session | None = None,
    enable_pchome_search_fallback: bool = True,
) -> dict[str, dict[str, PlatformQuote]]:
    sess = session or requests.Session()
    fetchers = {
        "coupang": CoupangFetcher(sess, timeout),
        "momo": MomoFetcher(sess, timeout),
        "pchome": PChomeFetcher(sess, timeout),
        "apple": AppleOfficialFetcher(sess, timeout),
    }
    pchome_search = PChomeSearchFetcher(sess, timeout)

    manual_map: dict[tuple[str, str], PlatformQuote] = {}
    if manual_quotes_path is not None and manual_quotes_path.is_file():
        for quote in load_manual_quotes(manual_quotes_path):
            if quote.verified:
                manual_map[(quote.sku_id, quote.platform)] = quote

    results: dict[str, dict[str, PlatformQuote]] = {}

    for item in items:
        item_quotes: dict[str, PlatformQuote] = {}
        targeted = target_sku_ids is None or item.sku_id in target_sku_ids

        for platform in _PLATFORM_ORDER:
            override = manual_map.get((item.sku_id, platform))
            if not targeted:
                if override:
                    item_quotes[platform] = override
                else:
                    item_quotes[platform] = _skipped_quote(item, platform)
                continue

            quote = fetchers[platform].fetch(item)
            if (
                platform == "pchome"
                and enable_pchome_search_fallback
                and should_fallback_pchome_search(item, quote)
            ):
                fallback = pchome_search.search_market_quote(item)
                if fallback.status == "ok":
                    quote = fallback
            if override and quote.status in _OVERRIDE_STATUSES:
                quote = override
            item_quotes[platform] = quote

            if delay_seconds > 0:
                time.sleep(delay_seconds)

        results[item.sku_id] = item_quotes

    return results


def _skipped_quote(item: WatchItem, platform: PlatformName) -> PlatformQuote:
    url = None
    packs = 1
    if platform == "coupang":
        url = item.coupang_url
        packs = item.coupang_packs or 1
    elif platform == "momo":
        url = item.momo_url
        packs = item.momo_packs or 1
    elif platform == "pchome":
        url = item.pchome_url
        packs = item.pchome_packs or 1
    elif platform == "apple":
        url = item.apple_official_url

    return PlatformQuote(
        sku_id=item.sku_id,
        platform=platform,
        status="skipped",
        fetched_at=now_taipei_iso(),
        url=url,
        packs=packs,
        verified=False,
    )