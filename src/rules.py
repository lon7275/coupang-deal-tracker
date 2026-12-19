"""Deal evaluation rules, claw machine scoring, and tiered verification selector.

All thresholds and formulas match the public snapshot specification in
`ku-peng-te-jia-zhui-zong-gong-kai-ban.html`.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from src.models import DailyPayload, PlatformQuote, RunSummary, WatchItem

SNACK_CATS = frozenset({"洋芋片", "餅乾"})
APPLE_CATS = frozenset({"iPhone", "iPad", "Mac", "Apple 生態"})
PC_CATS = frozenset({"電腦周邊"})
CHARGING_CATS = frozenset({"充電配件"})
LAPTOP_CATS = frozenset({"筆電"})
TECH_3C_CATS = APPLE_CATS | PC_CATS | CHARGING_CATS | LAPTOP_CATS

PLATFORM_LABELS = {
    "coupang": "酷澎",
    "momo": "momo",
    "pchome": "PChome",
}

KNOWN_BRANDS = frozenset({
    "樂事", "波的多", "卡迪那", "湖池屋", "品客", "卡樂比", "Chip Star", "華元",
    "孔雀", "乖乖", "義美", "可口", "旺旺", "77", "奧利奧", "麗滋", "掬水軒",
    "中祥", "福義軒", "喜年來", "麗芝士", "好麗友", "樂天", "明治", "格力高",
    "麥維他", "茱蒂絲", "老楊", "盛香珍", "萊佳", "百樂順", "Gery", "Kid-O",
    "皇冠", "可樂果", "滿天星", "寶咔咔", "聯華食品", "雀巢", "琣伯莉", "Walkers",
    "好時", "Milka", "農心", "海太", "三立", "不二家", "櫻桃爺爺", "六月初一",
    "龜田", "三幸", "岡田屋", "KAKA", "青澤", "健司",
})

TAB_DEFS: list[tuple[str, list[str] | None]] = [
    ("全部", None),
    ("零食", ["洋芋片", "餅乾"]),
    ("電腦周邊", ["電腦周邊"]),
    ("充電", ["充電配件"]),
    ("筆電", ["筆電"]),
    ("Apple", ["iPhone", "iPad", "Mac", "Apple 生態"]),
]

DEFAULT_POPULARITY = {
    "snack_or_charging": {"reviews": 300, "rating": 4.5},
    "pc_peripherals": {"reviews": 100, "rating": 4.5},
    "laptop": {"reviews": 20, "rating": 4.3},
}

_DIM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)\s*[x×*]\s*(\d+(?:\.\d+)?)")


def is_snack(category: str) -> bool:
    return category in SNACK_CATS


def is_apple(category: str) -> bool:
    return category in APPLE_CATS


def subtype_of(category: str, brand: str, flavor: str, title: str) -> str | None:
    if category != "餅乾":
        return None
    text = f"{brand} {flavor} {title}"
    if re.search(r"可樂果|滿天星|寶咔咔|波塔庫米|聯華食品", text) or brand == "卡迪那":
        return "聯華零食"
    if "消化餅" in text:
        return "消化餅"
    if re.search(r"威化|哈斯餅", text):
        return "威化餅"
    if "蝦餅" in text:
        return "蝦餅"
    if re.search(r"米餅|米果|仙貝|雪餅|米米脆|米小餅|柿種", text):
        return "米餅/米果"
    if "蛋捲" in text:
        return "蛋捲"
    if "蘇打餅" in text:
        return "蘇打餅"
    if "夾心" in text:
        return "夾心餅乾"
    if "燕麥" in text:
        return "燕麥餅"
    if re.search(r"蔬菜|蔬果", text):
        return "蔬菜餅"
    if re.search(r"起司|芝士|帕瑪森|帕馬森", text):
        return "起司餅"
    if "手工" in text:
        return "手工餅乾"
    if re.search(r"巧克力|可可", text):
        return "巧克力餅乾"
    return "其他餅乾"


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _round_half_up(value: float) -> int:
    """Match JS Math.round() for non-negative scores."""
    return int(value + 0.5)


def claw_score(
    item: WatchItem | dict[str, Any],
    coupang_per: float | None = None,
) -> int | None:
    """Compute claw-machine suitability score (0-100), matching frontend JS exactly."""
    if isinstance(item, dict):
        category = str(item.get("category", ""))
        brand = str(item.get("brand", ""))
        flavor = str(item.get("flavor", ""))
        title = str(item.get("title", ""))
        grams = item.get("grams")
        dims = item.get("packageDimensions") or item.get("package_dimensions")
        per = coupang_per if coupang_per is not None else item.get("coupangPer")
    else:
        category = item.category
        brand = item.brand
        flavor = item.flavor
        title = item.title
        grams = item.grams
        dims = item.package_dimensions
        per = coupang_per

    if not is_snack(category) or per is None or per <= 0 or grams is None:
        return None

    st = subtype_of(category, brand, flavor, title)
    if category == "洋芋片" or st == "蝦餅" or brand in {"可樂果", "滿天星", "寶咔咔"}:
        puff = 18
    elif st in {"米餅/米果", "威化餅", "蛋捲"}:
        puff = 10
    elif st in {"蘇打餅", "消化餅"}:
        puff = 4
    else:
        puff = 6

    dim_match = _DIM_RE.search(str(dims)) if dims else None
    if dim_match:
        vol = float(dim_match.group(1)) * float(dim_match.group(2)) * float(dim_match.group(3))
    else:
        vol = float(grams) * puff

    score = (
        _clamp01(vol / 1200.0) * 40.0
        + (20.0 if brand in KNOWN_BRANDS else 6.0)
        + _clamp01((float(grams) / float(per)) / 5.0) * 20.0
        + _clamp01((25.0 - float(per)) / 25.0) * 20.0
    )
    return _round_half_up(score)


def _quote_unit_price(
    quote: PlatformQuote | None,
    fallback_total: float | None,
    fallback_packs: int | None,
) -> tuple[float | None, float | None, int | None]:
    """Return (unit_price, total_price, packs) from quote or seed fallback."""
    if quote is not None and quote.total_price is not None:
        packs = quote.packs if quote.packs and quote.packs > 0 else (fallback_packs or 1)
        return round(quote.total_price / packs, 2), float(quote.total_price), packs
    if fallback_total is not None:
        packs = fallback_packs if fallback_packs and fallback_packs > 0 else 1
        return round(fallback_total / packs, 2), float(fallback_total), packs
    return None, None, fallback_packs


def _tier_bucket(category: str) -> str:
    if category in SNACK_CATS:
        return "零食"
    if category in APPLE_CATS:
        return "Apple"
    return category


def select_verification_targets(
    items: list[WatchItem],
    quotes_by_sku: dict[str, dict[str, PlatformQuote]],
    top_gap_per_cat: int = 5,
    top_claw_snacks: int = 5,
    top_3c_deep_extra: int = 2,
) -> set[str]:
    """Tiered verification selector: top 5 gap/category + top 5 claw snacks + top 2 3C discounts."""
    selected: set[str] = set()
    by_bucket: dict[str, list[tuple[float, float, WatchItem]]] = {}
    snack_scores: list[tuple[int, str]] = []

    for item in items:
        qd = quotes_by_sku.get(item.sku_id, {})
        c_per, _, _ = _quote_unit_price(qd.get("coupang"), item.seed_coupang_total, item.coupang_packs)
        m_per, _, _ = _quote_unit_price(qd.get("momo"), item.seed_momo_total, item.momo_packs)
        p_per, _, _ = _quote_unit_price(qd.get("pchome"), item.seed_pchome_total, item.pchome_packs)

        refs = [v for v in (m_per, p_per) if v is not None]
        ref_per = min(refs) if refs else None

        est_gap = 0.0
        coupang_disc = -1.0
        if c_per is not None and ref_per is not None and c_per > 0 and ref_per > 0:
            disc = (ref_per - c_per) / ref_per * 100.0
            rev = (c_per - ref_per) / c_per * 100.0
            est_gap = max(disc, rev)
            coupang_disc = disc

        if item.apple_official_total and c_per is not None:
            apple_disc = (item.apple_official_total - c_per) / item.apple_official_total * 100.0
            est_gap = max(est_gap, apple_disc)
            coupang_disc = max(coupang_disc, apple_disc)

        bucket = _tier_bucket(item.category)
        by_bucket.setdefault(bucket, []).append((est_gap, coupang_disc, item))

        if is_snack(item.category) and c_per is not None and c_per <= 25:
            score = claw_score(item, coupang_per=c_per)
            if score is not None:
                snack_scores.append((score, item.sku_id))

    for bucket, entries in by_bucket.items():
        entries_by_gap = sorted(entries, key=lambda x: x[0], reverse=True)
        for _, _, it in entries_by_gap[:top_gap_per_cat]:
            selected.add(it.sku_id)

        if any(it.category in TECH_3C_CATS for _, _, it in entries):
            entries_by_disc = sorted(entries, key=lambda x: x[1], reverse=True)
            for disc, it in [(d, i) for _, d, i in entries_by_disc[:top_3c_deep_extra]]:
                if disc > 0:
                    selected.add(it.sku_id)

    snack_scores.sort(key=lambda x: x[0], reverse=True)
    for _, sku_id in snack_scores[:top_claw_snacks]:
        selected.add(sku_id)

    return selected


def _check_popularity(
    item: WatchItem,
    qd: dict[str, PlatformQuote],
    pop_cfg: dict[str, dict[str, float]],
) -> tuple[bool, str | None]:
    if is_apple(item.category):
        return True, None
    if is_snack(item.category) or item.category in CHARGING_CATS:
        need = pop_cfg["snack_or_charging"]
    elif item.category in PC_CATS:
        need = pop_cfg["pc_peripherals"]
    elif item.category in LAPTOP_CATS:
        need = pop_cfg["laptop"]
    else:
        return True, None

    req_reviews = int(need["reviews"])
    req_rating = float(need["rating"])
    has_any = False
    for plat in ("coupang", "momo", "pchome"):
        q = qd.get(plat)
        if q is None:
            continue
        if q.review_count is not None or q.rating is not None:
            has_any = True
        if (
            q.review_count is not None
            and q.rating is not None
            and q.review_count >= req_reviews
            and q.rating >= req_rating
        ):
            return True, None

    if not has_any:
        return False, f"熱門度不足（尚無評論數／評分資料，需任一平台評論 ≥{req_reviews} 且評分 ≥{req_rating}）"
    return False, f"熱門度不足（需任一平台評論 ≥{req_reviews} 且評分 ≥{req_rating}）"


def _fmt_verified_at(fetched_at: str | None) -> str | None:
    if not fetched_at:
        return None
    # Convert 2026-12-19T10:18:00+08:00 -> 2026-12-19 10:18
    cleaned = fetched_at.replace("T", " ")
    return cleaned[:16]


def _days_until_expiry(expiry_date: str | None, run_date: str) -> int | None:
    if not expiry_date:
        return None
    try:
        return (date.fromisoformat(expiry_date[:10]) - date.fromisoformat(run_date[:10])).days
    except ValueError:
        return None


def evaluate_daily(
    items: list[WatchItem],
    quotes_by_sku: dict[str, dict[str, PlatformQuote]],
    history_by_sku: dict[str, list[dict[str, Any]]],
    run_date: str,
    run_timestamp: str,
    rules_cfg: dict[str, Any] | None = None,
) -> DailyPayload:
    """Evaluate all watched items and produce the frontend-ready DailyPayload."""
    pop_cfg = dict(DEFAULT_POPULARITY)
    apple_official_threshold = 15.0
    snack_max_per_pack = 25.0
    if rules_cfg:
        pop_cfg.update(rules_cfg.get("popularity_thresholds", {}))
        apple_official_threshold = float(rules_cfg.get("apple_official_threshold_pct", 15.0))
        snack_max_per_pack = float(rules_cfg.get("snack_max_per_pack_ntd", 25.0))

    deals: list[dict[str, Any]] = []
    reverse: list[dict[str, Any]] = []
    claw: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []

    excluded_oos = 0
    excluded_expiry = 0
    excluded_over_25 = 0
    verified_quotes = 0
    blocked_quotes = 0
    error_quotes = 0

    for item in items:
        qd = quotes_by_sku.get(item.sku_id, {})
        for q in qd.values():
            if q.verified:
                verified_quotes += 1
            if q.status == "blocked":
                blocked_quotes += 1
            elif q.status == "error":
                error_quotes += 1

        cq = qd.get("coupang")
        mq = qd.get("momo")
        pq = qd.get("pchome")
        aq = qd.get("apple")

        # Exclusion 1: confirmed Coupang out-of-stock (counted only, never shown by name)
        if cq is not None and (cq.in_stock is False or cq.status == "oos"):
            excluded_oos += 1
            continue

        c_per, c_total, c_packs = _quote_unit_price(cq, item.seed_coupang_total, item.coupang_packs)
        m_oos = mq is not None and (mq.in_stock is False or mq.status == "oos")
        p_oos = pq is not None and (pq.in_stock is False or pq.status == "oos")

        m_per, m_total, m_packs = (
            (None, None, item.momo_packs)
            if m_oos
            else _quote_unit_price(mq, item.seed_momo_total, item.momo_packs)
        )
        p_per, p_total, p_packs = (
            (None, None, item.pchome_packs)
            if p_oos
            else _quote_unit_price(pq, item.seed_pchome_total, item.pchome_packs)
        )

        # Snack exclusions: expiry < 90 days or Coupang per-pack > NT$25
        expiry_date = cq.expiry_date if cq else None
        if is_snack(item.category):
            days_left = _days_until_expiry(expiry_date, run_date)
            if days_left is not None and days_left < 90:
                excluded_expiry += 1
                continue
            if c_per is not None and c_per > snack_max_per_pack:
                excluded_over_25 += 1
                continue

        c_verified = bool(cq and cq.verified)
        m_verified = bool(mq and mq.verified and not m_oos)
        p_verified = bool(pq and pq.verified and not p_oos)

        # Reference platform = cheaper in-stock platform among momo & pchome
        ref_options: list[tuple[str, float, bool]] = []
        if m_per is not None:
            ref_options.append(("momo", m_per, m_verified))
        if p_per is not None:
            ref_options.append(("pchome", p_per, p_verified))
        ref_options.sort(key=lambda x: x[1])

        ref_platform: str | None = ref_options[0][0] if ref_options else None
        ref_per: float | None = ref_options[0][1] if ref_options else None
        ref_verified: bool = ref_options[0][2] if ref_options else False

        discount_pct: float | None = None
        reverse_pct: float | None = None
        direction: str | None = None
        cheaper_platform: str | None = None

        if c_per is not None and ref_per is not None and c_per > 0 and ref_per > 0:
            discount_pct = round((ref_per - c_per) / ref_per * 100.0, 1)
            reverse_pct = round((c_per - ref_per) / c_per * 100.0, 1)
            if c_per < ref_per:
                direction = "coupang-cheaper"
                cheaper_platform = "coupang"
            elif ref_per < c_per:
                direction = "other-cheaper"
                cheaper_platform = ref_platform
            else:
                direction = "equal"
                cheaper_platform = None
        elif c_per is not None:
            cheaper_platform = "coupang"

        # Apple official benchmark
        apple_official_total: float | None = (
            float(aq.total_price)
            if (aq is not None and aq.verified and aq.total_price is not None)
            else item.apple_official_total
        )
        apple_official_pct: float | None = None
        apple_deal_platform: str | None = None
        apple_deal_eligible = False

        if is_apple(item.category) and apple_official_total and apple_official_total > 0:
            verified_prices: list[tuple[str, float]] = []
            if c_verified and c_per is not None:
                verified_prices.append(("coupang", c_per))
            if m_verified and m_per is not None:
                verified_prices.append(("momo", m_per))
            if p_verified and p_per is not None:
                verified_prices.append(("pchome", p_per))
            if verified_prices:
                verified_prices.sort(key=lambda x: x[1])
                best_plat, best_price = verified_prices[0]
                apple_deal_platform = best_plat
                apple_official_pct = round(
                    (apple_official_total - best_price) / apple_official_total * 100.0, 1
                )
                if apple_official_pct >= apple_official_threshold and item.spec_confirmed:
                    apple_deal_eligible = True

        popular, pop_reason = _check_popularity(item, qd, pop_cfg)

        # Build pending reasons
        pending_reasons: list[str] = []
        if not c_verified:
            if cq and cq.status == "blocked":
                pending_reasons.append("酷澎價未核實（遇反爬封鎖，沿用估算）")
            else:
                pending_reasons.append("酷澎價未核實（彙整估算）")
        if ref_platform is not None and not ref_verified:
            ref_label = PLATFORM_LABELS[ref_platform]
            ref_q = qd.get(ref_platform)
            if ref_q and ref_q.status == "blocked":
                pending_reasons.append(f"{ref_label}對照價未核實（遇反爬封鎖）")
            else:
                pending_reasons.append(f"{ref_label}對照價未核實（估算）")
        if not item.spec_confirmed:
            pending_reasons.append("規格待確認")
        if not item.source_aligned:
            pending_reasons.append("貨源待確認（貨源（公司貨/平輸）、保固、賣家類型未核實）")
        if not popular and pop_reason:
            pending_reasons.append(pop_reason)

        bilateral_ok = (
            c_verified
            and ref_platform is not None
            and ref_verified
            and item.spec_confirmed
            and item.source_aligned
            and popular
        )

        threshold = float(item.threshold_pct)
        coupang_deal_ok = (
            bilateral_ok
            and direction == "coupang-cheaper"
            and discount_pct is not None
            and discount_pct >= threshold
        )
        reverse_deal_ok = (
            bilateral_ok
            and direction == "other-cheaper"
            and reverse_pct is not None
            and reverse_pct >= threshold
        )
        deal_eligible = coupang_deal_ok or reverse_deal_ok

        verified_times = [
            _fmt_verified_at(q.fetched_at)
            for q in (cq, mq, pq)
            if q is not None and q.verified and q.fetched_at
        ]
        last_verified = max(verified_times) if verified_times else None

        record: dict[str, Any] = {
            "skuId": item.sku_id,
            "aggregatorTotal": None,
            "appleDealEligible": apple_deal_eligible,
            "appleDealPlatform": apple_deal_platform,
            "appleOfficialPct": apple_official_pct,
            "appleOfficialTotal": apple_official_total,
            "appleOfficialUrl": item.apple_official_url,
            "brand": item.brand,
            "category": item.category,
            "cheaperPlatform": cheaper_platform,
            "coupangPacks": c_packs,
            "coupangPer": c_per,
            "coupangRating": cq.rating if cq else None,
            "coupangReviewCount": cq.review_count if cq else None,
            "coupangSalesRank": cq.sales_rank if cq else None,
            "coupangTotal": c_total,
            "coupangUrl": (cq.url if cq and cq.url else item.coupang_url),
            "coupangVerified": c_verified,
            "coupangVerifiedAt": _fmt_verified_at(cq.fetched_at) if c_verified and cq else None,
            "dealEligible": deal_eligible,
            "direction": direction,
            "discountPct": discount_pct,
            "expiryDate": expiry_date,
            "flavor": item.flavor,
            "freshness": None,
            "grams": item.grams,
            "history": list(history_by_sku.get(item.sku_id, []))[-30:],
            "inStock": True,
            "lastVerified": last_verified,
            "momoInStock": (False if m_oos else (mq.in_stock if mq else None)),
            "momoMatch": item.momo_match,
            "momoPacks": m_packs,
            "momoPer": m_per,
            "momoRating": mq.rating if mq else None,
            "momoReviewCount": mq.review_count if mq else None,
            "momoSalesRank": mq.sales_rank if mq else None,
            "momoTotal": m_total,
            "momoUrl": (mq.url if mq and mq.url else item.momo_url),
            "momoVerified": m_verified,
            "momoVerifiedAt": _fmt_verified_at(mq.fetched_at) if m_verified and mq else None,
            "packCheckNote": None,
            "packageDimensions": item.package_dimensions,
            "pchomeInStock": (False if p_oos else (pq.in_stock if pq else None)),
            "pchomeMatch": item.pchome_match,
            "pchomePacks": p_packs,
            "pchomePer": p_per,
            "pchomeRating": pq.rating if pq else None,
            "pchomeReviewCount": pq.review_count if pq else None,
            "pchomeSalesRank": pq.sales_rank if pq else None,
            "pchomeTotal": p_total,
            "pchomeUrl": (pq.url if pq and pq.url else item.pchome_url),
            "pchomeVerified": p_verified,
            "pchomeVerifiedAt": _fmt_verified_at(pq.fetched_at) if p_verified and pq else None,
            "pendingReasons": [] if (coupang_deal_ok or reverse_deal_ok or apple_deal_eligible) else pending_reasons,
            "popular": popular,
            "popularityScore": None,
            "priceAnomalyNote": None,
            "refPer": ref_per,
            "refPlatform": ref_platform,
            "reversePct": reverse_pct,
            "sourceAligned": item.source_aligned,
            "sourceNote": item.source_note,
            "specConfirmed": item.spec_confirmed,
            "specNote": item.spec_note,
            "thresholdPct": threshold,
            "title": item.title,
            "verifyNote": None,
            "wowTotal": cq.wow_total if cq else None,
        }

        # Routing
        if coupang_deal_ok or apple_deal_eligible:
            deals.append(record)
        elif reverse_deal_ok:
            reverse.append(record)
        else:
            gap_max = max(
                discount_pct if discount_pct is not None else -1.0,
                reverse_pct if reverse_pct is not None else -1.0,
                apple_official_pct if (apple_official_pct is not None and is_apple(item.category)) else -1.0,
            )
            only_pop_failed = (
                c_verified
                and ref_verified
                and item.spec_confirmed
                and item.source_aligned
                and not popular
            )
            qualifies_pending = (
                (gap_max >= threshold * 2.0) if only_pop_failed else (gap_max >= threshold)
            )

            if qualifies_pending:
                candidates.append(record)
            elif is_snack(item.category) and c_verified and c_per is not None and item.grams:
                record["pendingReasons"] = []
                claw.append(record)

    # Sort claw by g/NT$ descending
    claw.sort(key=lambda r: (r["grams"] or 0.0) / (r["coupangPer"] or 1.0), reverse=True)

    # Build category tabs matching active tracked items
    tabs: list[dict[str, Any]] = []
    for key, cats in TAB_DEFS:
        count = len(items) if cats is None else sum(1 for it in items if it.category in cats)
        tabs.append({"key": key, "cats": cats, "count": count})

    # Human-readable today summary lines
    today_notes: list[str] = []
    if deals:
        deal_briefs = []
        for d in deals[:5]:
            if d["appleDealEligible"] and d["appleOfficialPct"] is not None:
                deal_briefs.append(f"{d['brand']} {d['flavor']} NT${d['coupangPer']:g}（低於官網 {d['appleOfficialPct']}%）")
            else:
                deal_briefs.append(f"{d['brand']} {d['flavor']} 便宜 {d['discountPct']}%")
        today_notes.append(f"雙邊核實特價 {len(deals)} 款：" + "、".join(deal_briefs))
    else:
        today_notes.append("雙邊核實特價 0 款：本次無同時達門檻且雙邊核實對齊之特價品項")

    today_notes.append(
        f"反向特價 {len(reverse)} 款"
        + ("：momo／PChome 無同規格反向便宜達門檻且雙邊核實者" if not reverse else "")
    )
    today_notes.append(
        f"待核實候選 {len(candidates)} 款：估算價差達門檻但尚缺雙邊核實、規格或貨源對齊"
    )
    today_notes.append(
        f"排除：缺貨 {excluded_oos} 款、效期剩不到 3 個月 {excluded_expiry} 款、每包超過 NT$25 {excluded_over_25} 款（皆只報款數、不顯示名稱）"
    )

    summary = RunSummary(
        run_date=run_date,
        run_timestamp=run_timestamp,
        total_scanned=len(items),
        total_tracked=len(items),
        deals_count=len(deals),
        reverse_count=len(reverse),
        candidates_count=len(candidates),
        claw_count=len(claw),
        excluded_oos_count=excluded_oos,
        excluded_expiry_count=excluded_expiry,
        excluded_over_25_count=excluded_over_25,
        verified_quotes_count=verified_quotes,
        blocked_quotes_count=blocked_quotes,
        error_quotes_count=error_quotes,
        today_notes=today_notes,
    )

    return DailyPayload(
        summary=summary,
        tabs=tabs,
        deals=deals,
        reverse=reverse,
        claw=claw,
        candidates=candidates,
    )
