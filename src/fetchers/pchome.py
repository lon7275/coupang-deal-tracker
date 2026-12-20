"""PChome 24h product API fetcher."""

from __future__ import annotations

import json
import re
from typing import Any

import requests

from src.fetchers import PlatformFetcher, now_taipei_iso
from src.models import PlatformQuote, WatchItem

PCHOME_API_TEMPLATE = (
    "https://ecapi-cdn.pchome.com.tw/ecshop/prodapi/v2/prod/{prod_id}"
    "&fields=Name,Price,Qty,Nick&_callback=jsonp_prod"
)
_PROD_ID_RE = re.compile(r"/prod/([^/?#]+)", re.I)


def extract_pchome_prod_id(url: str) -> str | None:
    match = _PROD_ID_RE.search(url)
    return match.group(1) if match else None


def parse_jsonp_payload(text: str) -> dict[str, Any] | None:
    text = text.strip()
    marker = "jsonp_prod("
    idx = text.find(marker)
    if idx < 0:
        return None
    start = idx + len(marker)
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    end: int | None = None
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end is None:
        return None
    try:
        payload = json.loads(text[start:end])
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return normalize_pchome_prod_record(payload)


def normalize_pchome_prod_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Unwrap PChome API envelopes that key rows by prod id suffix."""
    if "Name" in payload or "Price" in payload or "Qty" in payload:
        return payload
    for value in payload.values():
        if isinstance(value, dict) and (
            "Name" in value or "Price" in value or "Qty" in value
        ):
            return value
    return payload


class PChomeFetcher(PlatformFetcher):
    platform = "pchome"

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
            "Referer": "https://24h.pchome.com.tw/",
            "Accept": "*/*",
        }

    def fetch(self, item: WatchItem) -> PlatformQuote:
        base = self._base_quote(item)
        if not item.pchome_url:
            base.status = "skipped"
            return base

        prod_id = extract_pchome_prod_id(item.pchome_url)
        if not prod_id:
            base.status = "error"
            base.error = "Could not extract PChome prod_id from URL"
            return base

        try:
            resp = self._session.get(
                PCHOME_API_TEMPLATE.format(prod_id=prod_id),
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

            data = parse_jsonp_payload(resp.text)
            if not data:
                base.status = "error"
                base.error = "Malformed JSONP response"
                return base

            name = data.get("Name")
            if isinstance(name, str):
                base.raw_title = name

            price_block = data.get("Price")
            regular: float | None = None
            if isinstance(price_block, dict):
                regular = _coerce_price(price_block.get("P"))
            elif price_block is not None:
                regular = _coerce_price(price_block)

            qty_raw = data.get("Qty")
            try:
                qty = int(qty_raw) if qty_raw is not None else 0
            except (TypeError, ValueError):
                qty = 0

            packs = item.pchome_packs if item.pchome_packs and item.pchome_packs > 0 else 1
            base.packs = packs
            base.in_stock = qty > 0
            base.verified = True

            if regular is not None:
                base.total_price = regular

            # Qty 0 is common on the product API even when a regular price exists.
            # Keep the locked SKU and its price; stock is reported separately.
            if regular is not None and regular > 0:
                base.status = "ok" if base.in_stock else "oos"
            else:
                base.status = "oos" if not base.in_stock else "error"
                if base.status == "error":
                    base.error = "PChome product API returned no usable regular price"
            return base
        except requests.RequestException as exc:
            base.status = "error"
            base.error = str(exc)
            return base

    def _base_quote(self, item: WatchItem) -> PlatformQuote:
        return PlatformQuote(
            sku_id=item.sku_id,
            platform="pchome",
            status="error",
            fetched_at=now_taipei_iso(),
            url=item.pchome_url,
        )


def _coerce_price(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None