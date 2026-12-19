"""Coupang Taiwan product page fetcher."""

from __future__ import annotations

import json
import re
from typing import Any

import requests

from src.fetchers import PlatformFetcher, now_taipei_iso
from src.models import PlatformQuote, WatchItem

_BLOCK_MARKERS = (
    "access denied",
    "captcha",
    "bot detection",
    "challenge-platform",
    "akamai",
)

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}


class CoupangFetcher(PlatformFetcher):
    platform = "coupang"

    def __init__(
        self,
        session: requests.Session | None = None,
        timeout: float = 12.0,
    ) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout

    def fetch(self, item: WatchItem) -> PlatformQuote:
        packs = item.coupang_packs if item.coupang_packs and item.coupang_packs > 0 else 1
        base = PlatformQuote(
            sku_id=item.sku_id,
            platform="coupang",
            status="error",
            fetched_at=now_taipei_iso(),
            url=item.coupang_url,
            packs=packs,
        )
        if not item.coupang_url:
            base.status = "skipped"
            return base

        try:
            resp = self._session.get(
                item.coupang_url,
                headers=_BROWSER_HEADERS,
                timeout=self._timeout,
            )
            blocked = _detect_blocked(resp.status_code, resp.text)
            if blocked:
                base.status = "blocked"
                base.verified = False
                base.error = blocked
                return base
            if resp.status_code == 404:
                base.status = "not_found"
                base.error = "HTTP 404"
                return base
            if resp.status_code != 200:
                base.status = "error"
                base.error = f"HTTP {resp.status_code}"
                return base

            parsed = _parse_coupang_html(resp.text)
            if parsed.get("raw_title"):
                base.raw_title = parsed["raw_title"]
            if parsed.get("total_price") is not None:
                base.total_price = parsed["total_price"]
            if parsed.get("wow_total") is not None:
                base.wow_total = parsed["wow_total"]
            if parsed.get("in_stock") is not None:
                base.in_stock = parsed["in_stock"]
            if parsed.get("rating") is not None:
                base.rating = parsed["rating"]
            if parsed.get("review_count") is not None:
                base.review_count = parsed["review_count"]
            if parsed.get("expiry_date"):
                base.expiry_date = parsed["expiry_date"]
            if parsed.get("seller_type"):
                base.seller_type = parsed["seller_type"]

            if base.total_price is None:
                base.status = "error"
                base.error = "Could not parse Coupang regular price"
                return base

            base.verified = True
            base.status = "ok" if base.in_stock is not False else "oos"
            return base
        except requests.RequestException as exc:
            base.status = "error"
            base.error = str(exc)
            return base


def _detect_blocked(status_code: int, html: str) -> str | None:
    if status_code in (403, 429):
        return f"HTTP {status_code} Access Denied"
    lower = html.lower()
    for marker in _BLOCK_MARKERS:
        if marker in lower:
            return f"Blocked: {marker}"
    return None


def _parse_coupang_html(html: str) -> dict[str, Any]:
    out: dict[str, Any] = {}

    title_match = re.search(r"<title>([^<]+)</title>", html, re.I)
    if title_match:
        out["raw_title"] = title_match.group(1).strip()

    for pattern, field in (
        (r'"originalPrice"\s*:\s*([0-9]+)', "total_price"),
        (r'"salePrice"\s*:\s*([0-9]+)', "total_price"),
        (r'"priceValue"\s*:\s*([0-9]+)', "total_price"),
    ):
        if out.get("total_price") is not None:
            break
        match = re.search(pattern, html)
        if match:
            out["total_price"] = float(match.group(1))

    wow_match = re.search(
        r'"(?:wowPrice|memberPrice|rocketWowPrice)"\s*:\s*([0-9]+)',
        html,
    )
    if wow_match:
        out["wow_total"] = float(wow_match.group(1))

    rating_match = re.search(r'"ratingAverage"\s*:\s*([0-9.]+)', html)
    if rating_match:
        out["rating"] = float(rating_match.group(1))

    review_match = re.search(r'"ratingCount"\s*:\s*([0-9]+)', html)
    if review_match:
        out["review_count"] = int(review_match.group(1))

    expiry_match = re.search(r"效期[:：\s]*(\d{4}-\d{2}-\d{2})", html)
    if expiry_match:
        out["expiry_date"] = expiry_match.group(1)

    if re.search(r"第三方|판매자|Marketplace", html, re.I):
        out["seller_type"] = "第三方"
    elif re.search(r"酷澎|自營|Rocket", html):
        out["seller_type"] = "自營"

    if re.search(r'"soldOut"\s*:\s*true', html, re.I) or "품절" in html or "售完" in html:
        out["in_stock"] = False
    else:
        out["in_stock"] = True

    for blob in re.findall(
        r'<script[^>]*type="application/json"[^>]*>(.*?)</script>',
        html,
        re.I | re.DOTALL,
    ):
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        _merge_coupang_json(data, out)

    if out.get("total_price") is not None and out.get("wow_total") is not None:
        if out["wow_total"] == out["total_price"]:
            out.pop("wow_total", None)

    return out


def _merge_coupang_json(node: Any, out: dict[str, Any]) -> None:
    if isinstance(node, dict):
        if out.get("total_price") is None:
            for key in ("originalPrice", "salePrice", "price", "priceValue"):
                if key in node and isinstance(node[key], (int, float)):
                    out["total_price"] = float(node[key])
                    break
        if out.get("wow_total") is None:
            for key in ("wowPrice", "memberPrice", "rocketWowPrice"):
                if key in node and isinstance(node[key], (int, float)):
                    out["wow_total"] = float(node[key])
                    break
        if isinstance(node.get("ratingAverage"), (int, float)):
            out.setdefault("rating", float(node["ratingAverage"]))
        if isinstance(node.get("ratingCount"), int):
            out.setdefault("review_count", node["ratingCount"])
    elif isinstance(node, list):
        for item in node:
            _merge_coupang_json(item, out)