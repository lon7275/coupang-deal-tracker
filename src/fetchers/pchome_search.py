"""PChome 24h v4.3 public search fallback to find live in-stock market prices.

Search is only used when a locked product URL is missing, 404, or has no usable
price. Matching for 3C/Apple requires the same model, size, capacity, and
Wi-Fi/LTE, and rejects refurbished or used listings.
"""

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
_REFURB_NOISE = (
    "福利品", "福利機", "整新品", "整新機", "展示機", "二手", "中古",
    "refurbished", "refurb", "used",
)
_TECH_CATS = frozenset({
    "電腦周邊", "充電配件", "筆電", "iPhone", "iPad", "Mac", "Apple 生態",
})
_FAMILY_PATTERNS: tuple[tuple[str, str], ...] = (
    ("ipad pro", r"ipad\s*pro"),
    ("ipad air", r"ipad\s*air"),
    ("ipad mini", r"ipad\s*mini"),
    ("ipad", r"\bipad\b"),
    ("iphone pro max", r"iphone\s*\d+\s*pro\s*max"),
    ("iphone pro", r"iphone\s*\d+\s*pro(?!\s*max)"),
    ("iphone", r"iphone\s*\d+"),
    ("macbook pro", r"macbook\s*pro"),
    ("macbook air", r"macbook\s*air"),
    ("mac mini", r"mac\s*mini"),
    ("airpods pro", r"airpods\s*pro"),
    ("airpods", r"airpods"),
    ("watch ultra", r"watch\s*ultra"),
    ("watch se", r"watch\s*se"),
    ("pencil pro", r"pencil\s*pro"),
    ("magsafe", r"magsafe"),
    ("forerunner", r"forerunner"),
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


def _normalize_spec_text(text: str) -> str:
    s = text.lower().replace("　", " ")
    s = s.replace("wi-fi", "wifi").replace("wi fi", "wifi").replace("wi‑fi", "wifi")
    s = s.replace("行動網路", "cellular")
    s = re.sub(r"\blte\b", "cellular", s)
    s = re.sub(r"se\s*3", "se 3", s)
    s = re.sub(r"(\d+)\s*gb\b", r"\1g", s)
    s = re.sub(r"(\d+)\s*tb\b", r"\1tb", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:吋|inch|inches)\b", r"\1吋", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _is_refurb_listing(name: str) -> bool:
    lowered = name.lower()
    return any(tok.lower() in lowered for tok in _REFURB_NOISE)


def _extract_family(text: str) -> str | None:
    norm = _normalize_spec_text(text)
    for family, pattern in _FAMILY_PATTERNS:
        if re.search(pattern, norm):
            return family
    return None


def _extract_iphone_model(text: str) -> str | None:
    match = re.search(
        r"iphone\s*(\d+)\s*(pro\s*max|pro)?",
        _normalize_spec_text(text),
    )
    if not match:
        return None
    gen = match.group(1)
    variant = (match.group(2) or "").replace(" ", "")
    return f"iphone {gen} {variant}".strip()


def _extract_chip(text: str) -> str | None:
    match = re.search(r"\b(m\d+(?:\s*pro)?|a\d+(?:\s*pro)?)\b", _normalize_spec_text(text))
    if not match:
        return None
    return re.sub(r"\s+", " ", match.group(1)).strip()


def _extract_sizes(text: str) -> tuple[set[str], set[str]]:
    norm = _normalize_spec_text(text)
    inches = set(re.findall(r"(\d+(?:\.\d+)?)吋", norm))
    mms = set(re.findall(r"(\d+)\s*mm\b", norm))
    return inches, mms


def _extract_capacities(text: str) -> set[str]:
    norm = _normalize_spec_text(text)
    caps: set[str] = set()
    for num, unit in re.findall(r"(\d+)\s*(tb|g)\b", norm):
        caps.add(f"{int(num)}{unit}")
    return caps


def _extract_connectivity(text: str) -> str | None:
    norm = _normalize_spec_text(text)
    has_wifi = "wifi" in norm
    has_cellular = "cellular" in norm
    has_gps = "gps" in norm
    if has_cellular and has_wifi:
        return "wifi+cellular"
    if has_cellular:
        return "cellular"
    if has_wifi:
        return "wifi"
    if has_gps and has_cellular:
        return "gps+cellular"
    if has_gps:
        return "gps"
    return None


def _extract_model_numbers(text: str) -> set[str]:
    """Collect distinctive model tokens such as 265, G304, WH-1000XM5, MX Master 4."""
    norm = _normalize_spec_text(text)
    tokens: set[str] = set()
    for match in re.findall(r"forerunner\s*(\d+)", norm):
        tokens.add(f"forerunner {match}")
    for match in re.findall(r"airpods(?:\s*pro)?\s*(\d+)", norm):
        tokens.add(match)
    for match in re.findall(r"(?:watch\s*(?:ultra|se)|iphone)\s*(\d+)", norm):
        tokens.add(match)
    for match in re.findall(r"\b([a-z]{1,4}-?\d{2,}[a-z0-9-]*)\b", norm):
        tokens.add(match.replace(" ", ""))
    for match in re.findall(r"\b(g304\s*x|mx\s*master\s*\d+|mx\s*keys\s*s|switch\s*2|ns2)\b", norm):
        tokens.add(re.sub(r"\s+", " ", match))
    return tokens


def _connectivity_agrees(item_conn: str | None, listing_conn: str | None, listing_text: str) -> bool:
    if item_conn is None:
        return True
    listing_norm = _normalize_spec_text(listing_text)
    listing_has_cellular = "cellular" in listing_norm
    listing_has_wifi = "wifi" in listing_norm
    if item_conn in {"cellular", "wifi+cellular"}:
        if listing_has_wifi and not listing_has_cellular:
            return False
        if listing_conn in {"wifi", "gps"}:
            return False
        return listing_has_cellular or listing_conn in {"cellular", "wifi+cellular", "gps+cellular"}
    if item_conn == "wifi":
        if listing_has_cellular:
            return False
        return True
    if item_conn == "gps":
        return not listing_has_cellular
    if item_conn == "gps+cellular":
        return listing_has_cellular
    return True


def _three_c_specs_agree(item: WatchItem, listing_name: str) -> bool:
    """Require 3C/Apple model, size, capacity, and Wi-Fi/LTE to match."""
    item_text = f"{item.title} {item.flavor}"
    if _is_refurb_listing(listing_name):
        return False

    item_family = _extract_family(item_text)
    listing_family = _extract_family(listing_name)
    if item_family and listing_family and item_family != listing_family:
        return False
    if item_family and listing_family is None:
        # Listing omitted the family name; still require the family phrase.
        if item_family not in _normalize_spec_text(listing_name):
            return False
    if item_family and listing_family is None and item_family in {
        "ipad pro", "ipad air", "ipad mini", "iphone pro", "iphone pro max",
        "macbook pro", "macbook air", "forerunner",
    }:
        return False

    item_iphone = _extract_iphone_model(item_text)
    if item_iphone:
        listing_iphone = _extract_iphone_model(listing_name)
        if listing_iphone != item_iphone:
            return False

    item_chip = _extract_chip(item_text)
    listing_chip = _extract_chip(listing_name)
    if item_chip and listing_chip and item_chip != listing_chip:
        return False
    if item_chip and item.category in {"iPad", "Mac"} and listing_chip != item_chip:
        return False

    item_inches, item_mms = _extract_sizes(item_text)
    listing_inches, listing_mms = _extract_sizes(listing_name)
    if item_inches and listing_inches and item_inches.isdisjoint(listing_inches):
        return False
    if item_inches and not listing_inches:
        return False
    if item_mms and listing_mms and item_mms.isdisjoint(listing_mms):
        return False
    if item_mms and not listing_mms:
        return False

    item_caps = _extract_capacities(item_text)
    listing_caps = _extract_capacities(listing_name)
    if item_caps:
        if not item_caps.issubset(listing_caps):
            return False
        extra_storage = {
            cap for cap in listing_caps - item_caps
            if cap.endswith("tb") or (cap.endswith("g") and int(cap[:-1]) >= 64)
        }
        if extra_storage:
            return False

    if not _connectivity_agrees(
        _extract_connectivity(item_text),
        _extract_connectivity(listing_name),
        listing_name,
    ):
        return False

    item_models = _extract_model_numbers(item_text)
    listing_norm = _normalize_spec_text(listing_name)
    for token in item_models:
        compact = token.replace(" ", "")
        if token not in listing_norm and compact not in listing_norm.replace(" ", ""):
            # Generation numbers already enforced for iPhone; still require other model ids.
            if token.isdigit() and item_iphone:
                continue
            return False
    if "g304 x" in _normalize_spec_text(item_text) and "g304 x" not in listing_norm:
        return False
    if (
        re.search(r"\bg304\b", _normalize_spec_text(item_text))
        and "g304 x" not in _normalize_spec_text(item_text)
        and "g304 x" in listing_norm
    ):
        return False
    if item_family == "forerunner":
        item_fr = re.search(r"forerunner\s*(\d+)", _normalize_spec_text(item_text))
        listing_fr = re.search(r"forerunner\s*(\d+)", listing_norm)
        if not item_fr or not listing_fr or item_fr.group(1) != listing_fr.group(1):
            return False
    return True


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

    if _is_refurb_listing(name):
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
        if item.category in _TECH_CATS and not _three_c_specs_agree(item, name):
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
