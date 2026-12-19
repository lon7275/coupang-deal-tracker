"""Apple Taiwan official store price fetcher."""

from __future__ import annotations

import json
import re
from typing import Any

import requests

from src.fetchers import PlatformFetcher, now_taipei_iso
from src.models import PlatformQuote, WatchItem

_JSON_LD_RE = re.compile(
    r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
    re.I | re.DOTALL,
)


class AppleOfficialFetcher(PlatformFetcher):
    platform = "apple"

    def __init__(
        self,
        session: requests.Session | None = None,
        timeout: float = 12.0,
    ) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        }

    def fetch(self, item: WatchItem) -> PlatformQuote:
        base = PlatformQuote(
            sku_id=item.sku_id,
            platform="apple",
            status="error",
            fetched_at=now_taipei_iso(),
            url=item.apple_official_url,
            packs=1,
        )
        if not item.apple_official_url:
            base.status = "skipped"
            return base

        try:
            resp = self._session.get(
                item.apple_official_url,
                headers=self._headers,
                timeout=self._timeout,
            )
            if resp.status_code == 404:
                base.status = "not_found"
                base.error = "HTTP 404"
                return base
            if resp.status_code != 200:
                base.status = "error"
                base.error = f"HTTP {resp.status_code}"
                return base

            min_price = _minimum_retail_price(item.apple_official_total)
            price = _parse_retail_price(
                resp.text,
                min_price,
                reference_price=item.apple_official_total,
            )
            if price is None:
                base.status = "error"
                base.error = "Could not parse Apple retail price"
                return base

            base.total_price = price
            base.in_stock = True
            base.verified = True
            base.status = "ok"
            return base
        except requests.RequestException as exc:
            base.status = "error"
            base.error = str(exc)
            return base


def _minimum_retail_price(reference: float | None) -> float:
    if reference and reference > 0:
        return max(500.0, reference * 0.45)
    return 500.0


def _pick_best_price(
    candidates: list[float],
    reference_price: float | None = None,
) -> float | None:
    if not candidates:
        return None
    if reference_price and reference_price > 0:
        return min(candidates, key=lambda p: abs(p - reference_price))
    return min(candidates)


def _parse_retail_price(
    html: str,
    min_price: float,
    reference_price: float | None = None,
) -> float | None:
    candidates: list[float] = []
    for match in _JSON_LD_RE.finditer(html):
        raw = match.group(1).strip()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for price in _iter_ld_prices(data):
            if price >= min_price:
                candidates.append(price)

    if candidates:
        return _pick_best_price(candidates, reference_price)

    meta_match = re.search(
        r'property="product:price:amount"\s+content="([0-9.]+)"',
        html,
        re.I,
    )
    if meta_match:
        price = float(meta_match.group(1))
        if price >= min_price:
            return price

    for pattern in (
        r'data-autom="price"[^>]*>.*?NT\$([\d,]+)',
        r'"fullPrice"\s*:\s*([0-9]+)',
        r'"price"\s*:\s*"([0-9.]+)"',
    ):
        for m in re.finditer(pattern, html, re.I | re.DOTALL):
            price = _parse_ntd_number(m.group(1))
            if price is not None and price >= min_price:
                candidates.append(price)

    return _pick_best_price(candidates, reference_price)


def _iter_ld_prices(node: Any) -> list[float]:
    prices: list[float] = []
    if isinstance(node, list):
        for item in node:
            prices.extend(_iter_ld_prices(item))
        return prices
    if not isinstance(node, dict):
        return prices

    node_type = node.get("@type")
    types = node_type if isinstance(node_type, list) else [node_type]
    if "Product" in types or node_type == "Product":
        offers = node.get("offers")
        prices.extend(_prices_from_offers(offers))

    for key in ("@graph", "mainEntity"):
        if key in node:
            prices.extend(_iter_ld_prices(node[key]))
    return prices


def _prices_from_offers(offers: Any) -> list[float]:
    if offers is None:
        return []
    if isinstance(offers, list):
        out: list[float] = []
        for offer in offers:
            out.extend(_prices_from_offers(offer))
        return out
    if not isinstance(offers, dict):
        return []
    price = offers.get("price")
    if price is None:
        return []
    try:
        return [float(price)]
    except (TypeError, ValueError):
        return []


def _parse_ntd_number(raw: str) -> float | None:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None