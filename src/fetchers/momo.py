"""momo shopping product page fetcher."""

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
    "請重新登入",
)

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}


class MomoFetcher(PlatformFetcher):
    platform = "momo"

    def __init__(
        self,
        session: requests.Session | None = None,
        timeout: float = 12.0,
    ) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout

    def fetch(self, item: WatchItem) -> PlatformQuote:
        base = PlatformQuote(
            sku_id=item.sku_id,
            platform="momo",
            status="error",
            fetched_at=now_taipei_iso(),
            url=item.momo_url,
            packs=item.momo_packs if item.momo_packs and item.momo_packs > 0 else 1,
        )
        if not item.momo_url:
            base.status = "skipped"
            return base

        try:
            resp = self._session.get(
                item.momo_url,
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

            parsed = _parse_momo_html(resp.text)
            if parsed.get("raw_title"):
                base.raw_title = parsed["raw_title"]
            if parsed.get("total_price") is not None:
                base.total_price = parsed["total_price"]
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
                base.error = "Could not parse momo regular price"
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


def _parse_momo_html(html: str) -> dict[str, Any]:
    out: dict[str, Any] = {}

    title_match = re.search(r"<title>([^<]+)</title>", html, re.I)
    if title_match:
        out["raw_title"] = title_match.group(1).strip()

    meta_price = re.search(
        r'property="product:price:amount"\s+content="([0-9.]+)"',
        html,
        re.I,
    )
    if meta_price:
        out["total_price"] = float(meta_price.group(1))

    for key_pattern, field in (
        (r'"goodsPrice"\s*:\s*([0-9]+)', "total_price"),
        (r'"salePrice"\s*:\s*([0-9]+)', "total_price"),
        (r'"promoPrice"\s*:\s*([0-9]+)', "total_price"),
    ):
        if out.get("total_price") is not None:
            break
        match = re.search(key_pattern, html)
        if match:
            out["total_price"] = float(match.group(1))

    if out.get("total_price") is None:
        pr_match = re.search(
            r'class="prd-price[^"]*"[^>]*>.*?([\d,]+)\s*元',
            html,
            re.I | re.DOTALL,
        )
        if pr_match:
            out["total_price"] = float(pr_match.group(1).replace(",", ""))

    rating_match = re.search(r'"goodsRating"\s*:\s*"?([0-9.]+)"?', html)
    if rating_match:
        out["rating"] = float(rating_match.group(1))

    review_match = re.search(r'"ratingCount"\s*:\s*([0-9]+)', html)
    if not review_match:
        review_match = re.search(r'"commentCount"\s*:\s*([0-9]+)', html)
    if review_match:
        out["review_count"] = int(review_match.group(1))

    expiry_match = re.search(r"效期[:：\s]*(\d{4}-\d{2}-\d{2})", html)
    if expiry_match:
        out["expiry_date"] = expiry_match.group(1)

    if re.search(r"第三方|經銷商", html):
        out["seller_type"] = "第三方"
    elif re.search(r"自營|momo", html, re.I):
        out["seller_type"] = "自營"

    stock_flag = re.search(r'"isSoldOut"\s*:\s*(true|false)', html, re.I)
    if stock_flag:
        out["in_stock"] = stock_flag.group(1).lower() == "false"
    elif "售完" in html or "缺貨" in html:
        out["in_stock"] = False
    else:
        out["in_stock"] = True

    for blob in _json_blobs(html):
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        _merge_json_hints(data, out)

    return out


def _json_blobs(html: str) -> list[str]:
    return re.findall(
        r'<script[^>]*type="application/json"[^>]*>(.*?)</script>',
        html,
        re.I | re.DOTALL,
    )


def _merge_json_hints(node: Any, out: dict[str, Any]) -> None:
    if isinstance(node, dict):
        if out.get("total_price") is None:
            for key in ("goodsPrice", "salePrice", "price", "PromoPrice"):
                if key in node and isinstance(node[key], (int, float, str)):
                    try:
                        out["total_price"] = float(node[key])
                        break
                    except ValueError:
                        pass
        if isinstance(node.get("goodsRating"), (int, float)):
            out.setdefault("rating", float(node["goodsRating"]))
        if isinstance(node.get("ratingCount"), int):
            out.setdefault("review_count", node["ratingCount"])
    elif isinstance(node, list):
        for item in node:
            _merge_json_hints(item, out)