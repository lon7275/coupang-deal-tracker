"""PChome 24h v4.3 public search fallback to find live in-stock market prices."""

from __future__ import annotations

import re
import statistics
import urllib.parse
from typing import Any

import requests

from src.fetchers import now_taipei_iso
from src.models import PlatformQuote, WatchItem

PCHOME_SEARCH_API = "https://ecshweb.pchome.com.tw/search/v4.3/all/results?q={query}"

_ACCESSORY_NOISE = (
    "保護殼", "保護套", "保護貼", "鋼化膜", "鏡頭貼", "防塵塞", "耳塞", "掛繩",
    "收納盒", "收納包", "清潔筆", "錶帶", "充電座", "支架", "轉接頭", "二手",
    "福利品", "展示機", "身體乳", "沐浴", "洗髮", "防曬", "面膜", "變壓器",
    "45W", "60W", "85W",
)
_PACK_RE = re.compile(
    r"(?:[*xX×]\s*(\d+)\s*(?:包|入|盒|袋|組)?|(\d+)\s*(?:包|入|盒|袋)(?:/箱|/組|/袋)?)"
)
_SNACK_CATS = frozenset({"洋芋片", "餅乾"})


def build_search_query(item: WatchItem) -> str:
    """Build a concise PChome search query from WatchItem metadata."""
    if item.category in _SNACK_CATS:
        parts = [item.brand]
        # Keep core snack name (first token of flavor if short, else title prefix)
        flavor_clean = re.sub(r"口味$", "", item.flavor).strip()
        if flavor_clean:
            parts.append(flavor_clean.split()[0])
        if item.grams:
            g_str = f"{int(item.grams)}g" if float(item.grams).is_integer() else f"{item.grams:g}g"
            parts.append(g_str)
        return " ".join(parts)

    # 3C / Apple: trim verbose descriptors
    q = f"{item.brand} {item.flavor}"
    q = re.sub(r"原廠・|標準版|太空黑|午夜色|勃根地紅|白色|紫色|黑色|S/M|鈦金屬・高山錶環", " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return q[:48]


def extract_pack_count(name: str, default: int = 1) -> int:
    """Best-effort extraction of pack count from a PChome listing title."""
    matches = re.findall(r"(?:\d+\s*[gG克]\s*[*xX×]\s*)(\d+)\s*(?:包|入|盒|袋)", name)
    if matches:
        val = int(matches[0])
        if 1 <= val <= 100:
            return val
    matches_in = re.findall(r"(\d+)\s*(?:入/盒|袋入|包/箱|包/組|包/袋|盒/組|包|盒|袋)", name)
    for raw in matches_in:
        val = int(raw)
        if 1 <= val <= 100:
            return val
    return default


def _reference_unit_price(item: WatchItem) -> float | None:
    candidates: list[float] = []
    if item.apple_official_total:
        candidates.append(float(item.apple_official_total))
    if item.seed_pchome_total:
        p = item.pchome_packs or 1
        candidates.append(float(item.seed_pchome_total) / p)
    if item.seed_momo_total:
        p = item.momo_packs or 1
        candidates.append(float(item.seed_momo_total) / p)
    if item.seed_coupang_total:
        p = item.coupang_packs or 1
        candidates.append(float(item.seed_coupang_total) / p)
    return statistics.median(candidates) if candidates else None


def _is_relevant_listing(item: WatchItem, prod: dict[str, Any]) -> tuple[bool, int, float]:
    """Check if a PChome search result plausibly matches `item` and return (ok, packs, unit_price)."""
    name = str(prod.get("Name") or "")
    price_raw = prod.get("Price")
    if not name or price_raw is None:
        return False, 1, 0.0
    try:
        price = float(price_raw)
    except (TypeError, ValueError):
        return False, 1, 0.0
    if price <= 0:
        return False, 1, 0.0

    name_lower = name.lower()
    brand_lower = item.brand.lower()
    # Brand match (handle common aliases like Lay's / 樂事, Apple / 蘋果, glico / 格力高)
    brand_tokens = {brand_lower}
    if brand_lower == "apple":
        brand_tokens.add("蘋果")
    elif brand_lower == "樂事":
        brand_tokens.add("lay's")
        brand_tokens.add("lays")
    elif brand_lower == "glico":
        brand_tokens.add("格力高")
        brand_tokens.add("pretz")
        brand_tokens.add("百力滋")
    if not any(tok in name_lower for tok in brand_tokens):
        return False, 1, 0.0

    # Filter out accessories / unrelated beauty items unless target itself is a charger/cable
    is_accessory_target = any(k in item.title for k in ("充電器", "充電線", "線", "行動電源"))
    for noise in _ACCESSORY_NOISE:
        if noise in name and not (is_accessory_target and noise in ("充電座",)):
            return False, 1, 0.0

    # For MagSafe length specificity (1m vs 2m)
    if "2 公尺" in item.flavor or "2公尺" in item.flavor:
        if "1 公尺" in name or "1公尺" in name or "1m" in name_lower:
            return False, 1, 0.0
    if "1 公尺" in item.flavor or "1公尺" in item.flavor:
        if "2 公尺" in name or "2公尺" in name or "2m" in name_lower:
            return False, 1, 0.0

    # Key model & length token match for 3C / Apple
    if item.category not in _SNACK_CATS:
        for must_tok in (
            "AirPods Pro 3",
            "MagSafe",
            "MacBook Pro",
            "M5 Pro",
            "iPad Air",
            "Watch SE 3",
            "Ultra 4",
            "240W",
            "1.8m",
        ):
            if must_tok.lower() in item.title.lower() and must_tok.lower() not in name_lower:
                return False, 1, 0.0

    packs = extract_pack_count(name, default=1) if item.category in _SNACK_CATS else 1
    unit_price = round(price / packs, 2)

    ref_unit = _reference_unit_price(item)
    if ref_unit is not None and ref_unit > 0:
        if unit_price < ref_unit * 0.45 or unit_price > ref_unit * 2.2:
            return False, packs, unit_price
    elif item.category in _SNACK_CATS and not (4.0 <= unit_price <= 80.0):
        return False, packs, unit_price

    return True, packs, unit_price


class PChomeSearchFetcher:
    """Query PChome v4.3 public search API to obtain a live in-stock market quote."""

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
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
        }

    def search_market_quote(self, item: WatchItem) -> PlatformQuote:
        query = build_search_query(item)
        url = PCHOME_SEARCH_API.format(query=urllib.parse.quote(query))
        base = PlatformQuote(
            sku_id=item.sku_id,
            platform="pchome",
            status="not_found",
            fetched_at=now_taipei_iso(),
            url=item.pchome_url,
            packs=item.pchome_packs or 1,
            verified=False,
        )
        try:
            resp = self._session.get(url, headers=self._headers, timeout=self._timeout)
            if resp.status_code != 200:
                base.status = "error"
                base.error = f"Search HTTP {resp.status_code}"
                return base
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            base.status = "error"
            base.error = str(exc)
            return base

        prods = payload.get("Prods") or []
        matched: list[tuple[float, int, float, dict[str, Any]]] = []
        for prod in prods:
            if not isinstance(prod, dict):
                continue
            ok, packs, unit_price = _is_relevant_listing(item, prod)
            if ok:
                matched.append((unit_price, packs, float(prod["Price"]), prod))

        if not matched:
            base.status = "not_found"
            base.error = f"No relevant PChome search hit for '{query}'"
            return base

        # Pick lowest live in-stock matched unit price as current market low
        matched.sort(key=lambda x: x[0])
        _, best_packs, best_total, best_prod = matched[0]
        prod_id = best_prod.get("Id")
        return PlatformQuote(
            sku_id=item.sku_id,
            platform="pchome",
            status="ok",
            fetched_at=now_taipei_iso(),
            url=f"https://24h.pchome.com.tw/prod/{prod_id}" if prod_id else item.pchome_url,
            total_price=best_total,
            packs=best_packs,
            in_stock=True,
            verified=True,
            raw_title=str(best_prod.get("Name") or ""),
        )
