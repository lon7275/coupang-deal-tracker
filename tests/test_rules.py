"""Comprehensive tests for rules engine, claw scoring, exclusions, and golden replay."""

from __future__ import annotations

import json
from pathlib import Path

from src.models import PlatformQuote, WatchItem
from src.rules import claw_score, evaluate_daily, select_verification_targets
from src.watchlist import load_watchlist


def _q(
    sku_id: str,
    platform: str,
    total: float | None,
    *,
    packs: int = 1,
    verified: bool = True,
    in_stock: bool = True,
    status: str = "ok",
    rating: float | None = 4.8,
    reviews: int | None = 500,
    expiry: str | None = None,
) -> PlatformQuote:
    return PlatformQuote(
        sku_id=sku_id,
        platform=platform,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        fetched_at="2026-12-20T10:00:00+08:00",
        total_price=total,
        packs=packs,
        in_stock=in_stock,
        verified=verified,
        rating=rating,
        review_count=reviews,
        expiry_date=expiry,
    )


def test_claw_score_matches_frontend_formula() -> None:
    # Chips: 34g * 18 = 612 cm3 -> 612/1200*40=20.4; known brand Lay's (樂事)=20;
    # g/NT$=34/12.17=2.7937 -> /5*20=11.175; (25-12.17)/25*20=10.264 -> total 61.84 -> 62
    item = WatchItem(
        sku_id="s1",
        title="Lay's 樂事 洋芋片 34g 12包",
        brand="樂事",
        flavor="原味",
        category="洋芋片",
        threshold_pct=15,
        grams=34,
    )
    assert claw_score(item, coupang_per=12.17) == 62

    # Explicit dimensions override puffiness: 20 x 15 x 5 = 1500 -> clamped to 40
    item_dim = WatchItem(
        sku_id="s2",
        title="未知品牌 蘇打餅",
        brand="無名",
        flavor="原味",
        category="餅乾",
        threshold_pct=10,
        grams=50,
        package_dimensions="20x15x5",
    )
    # vol>=1200 -> 40, unknown brand -> 6, g/NT$=50/10=5 -> 20, (25-10)/25*20=12 -> 78
    assert claw_score(item_dim, coupang_per=10.0) == 78


def test_bilateral_coupang_deal_and_reverse_deal() -> None:
    item_deal = WatchItem(
        sku_id="d1",
        title="Anker 100W 充電器",
        brand="Anker",
        flavor="100W",
        category="充電配件",
        threshold_pct=15,
        spec_confirmed=True,
        source_aligned=True,
    )
    item_rev = WatchItem(
        sku_id="r1",
        title="Logitech G304 滑鼠",
        brand="Logitech",
        flavor="G304",
        category="電腦周邊",
        threshold_pct=15,
        spec_confirmed=True,
        source_aligned=True,
    )

    quotes = {
        "d1": {
            "coupang": _q("d1", "coupang", 800, reviews=400, rating=4.7),
            "momo": _q("d1", "momo", 1000, reviews=100, rating=4.6),
            "pchome": _q("d1", "pchome", 1200, reviews=100, rating=4.6),
        },
        "r1": {
            "coupang": _q("r1", "coupang", 1000, reviews=150, rating=4.6),
            "momo": _q("r1", "momo", 950, reviews=120, rating=4.6),
            "pchome": _q("r1", "pchome", 800, reviews=120, rating=4.6),
        },
    }

    payload = evaluate_daily([item_deal, item_rev], quotes, {}, "2026-12-20", "2026-12-20 10:00")
    assert len(payload.deals) == 1
    assert payload.deals[0]["skuId"] == "d1"
    # Reference must be cheaper of momo (1000) & pchome (1200) -> momo 1000 -> (1000-800)/1000 = 20.0%
    assert payload.deals[0]["refPlatform"] == "momo"
    assert payload.deals[0]["discountPct"] == 20.0

    assert len(payload.reverse) == 1
    assert payload.reverse[0]["skuId"] == "r1"
    # Cheaper reference is pchome 800 vs coupang 1000 -> (1000-800)/1000 = 20.0%
    assert payload.reverse[0]["refPlatform"] == "pchome"
    assert payload.reverse[0]["reversePct"] == 20.0
    assert payload.reverse[0]["direction"] == "other-cheaper"


def test_apple_official_15_pct_or_rule() -> None:
    magsafe = WatchItem(
        sku_id="a1",
        title="Apple MagSafe 充電器 1m",
        brand="Apple",
        flavor="MagSafe 1m",
        category="Apple 生態",
        threshold_pct=10,
        apple_official_total=1290,
        spec_confirmed=True,
        source_aligned=False,  # three platforms not aligned, still qualifies via Apple official benchmark
    )
    watch_unconfirmed = WatchItem(
        sku_id="a2",
        title="Apple Watch SE 3 44mm",
        brand="Apple",
        flavor="Watch SE 3",
        category="Apple 生態",
        threshold_pct=10,
        apple_official_total=8900,
        spec_confirmed=False,  # unconfirmed spec -> must stay in candidates
        source_aligned=False,
    )

    quotes = {
        "a1": {
            "coupang": _q("a1", "coupang", 988, reviews=None, rating=None),
            "pchome": _q("a1", "pchome", 999, reviews=None, rating=None),
            "apple": _q("a1", "apple", 1290, reviews=None, rating=None),
        },
        "a2": {
            "coupang": _q("a2", "coupang", 7489, reviews=None, rating=None),
            "momo": _q("a2", "momo", 8900, reviews=None, rating=None),
            "apple": _q("a2", "apple", 8900, reviews=None, rating=None),
        },
    }

    payload = evaluate_daily([magsafe, watch_unconfirmed], quotes, {}, "2026-12-20", "2026-12-20 10:00")
    assert [d["skuId"] for d in payload.deals] == ["a1"]
    assert payload.deals[0]["appleDealEligible"] is True
    assert payload.deals[0]["appleOfficialPct"] == 23.4
    assert [c["skuId"] for c in payload.candidates] == ["a2"]


def test_exclusions_and_claw_ranking() -> None:
    oos_item = WatchItem("e1", "缺貨餅乾", "義美", "缺貨", "餅乾", 10, grams=50)
    exp_item = WatchItem("e2", "即期餅乾", "義美", "即期", "餅乾", 10, grams=50)
    over_item = WatchItem("e3", "太貴餅乾", "義美", "太貴", "餅乾", 10, grams=50)
    claw_low = WatchItem("c1", "小包A", "義美", "A", "餅乾", 10, grams=20)
    claw_high = WatchItem("c2", "大包B", "義美", "B", "餅乾", 10, grams=50)

    quotes = {
        "e1": {"coupang": _q("e1", "coupang", 15, in_stock=False, status="oos")},
        "e2": {"coupang": _q("e2", "coupang", 15, expiry="2027-02-01")},  # 43 days < 90
        "e3": {"coupang": _q("e3", "coupang", 26)},  # > NT$25
        "c1": {"coupang": _q("c1", "coupang", 10, expiry="2027-08-01")},  # 2.0 g/NT$
        "c2": {"coupang": _q("c2", "coupang", 10, expiry="2027-08-01")},  # 5.0 g/NT$
    }

    payload = evaluate_daily(
        [oos_item, exp_item, over_item, claw_low, claw_high],
        quotes,
        {},
        "2026-12-20",
        "2026-12-20 10:00",
    )
    assert payload.summary.excluded_oos_count == 1
    assert payload.summary.excluded_expiry_count == 1
    assert payload.summary.excluded_over_25_count == 1

    # Excluded items must NEVER appear in any rendered list
    all_ids = {
        r["skuId"] for r in (payload.deals + payload.reverse + payload.claw + payload.candidates)
    }
    assert all_ids == {"c1", "c2"}
    assert [r["skuId"] for r in payload.claw] == ["c2", "c1"]


def test_golden_snapshot_22_items_replay() -> None:
    """Replaying the 22 seed items with golden quotes reproduces exact 3 deals / 1 claw / 18 candidates."""
    golden = json.loads(Path("data/golden_snapshot.json").read_text(encoding="utf-8"))["data"]
    items = load_watchlist()[:22]
    golden_flat = golden["deals"] + golden["reverse"] + golden["claw"] + golden["candidates"]
    assert len(items) == len(golden_flat) == 22

    quotes_by_sku: dict[str, dict[str, PlatformQuote]] = {}
    history_by_sku: dict[str, list[dict]] = {}
    for item, g in zip(items, golden_flat):
        qd: dict[str, PlatformQuote] = {}
        for plat, packs_key in (
            ("coupang", "coupangPacks"),
            ("momo", "momoPacks"),
            ("pchome", "pchomePacks"),
        ):
            total = g.get(f"{plat}Total")
            ver = bool(g.get(f"{plat}Verified"))
            if total is not None:
                qd[plat] = PlatformQuote(
                    sku_id=item.sku_id,
                    platform=plat,  # type: ignore[arg-type]
                    status="ok",
                    fetched_at=g.get(f"{plat}VerifiedAt") or "2026-12-19 10:18",
                    url=g.get(f"{plat}Url"),
                    total_price=total,
                    packs=g.get(packs_key) or 1,
                    in_stock=True,
                    verified=ver,
                    rating=g.get(f"{plat}Rating"),
                    review_count=g.get(f"{plat}ReviewCount"),
                    expiry_date=g.get("expiryDate") if plat == "coupang" else None,
                    wow_total=g.get("wowTotal") if plat == "coupang" else None,
                )
        if g.get("appleOfficialTotal") is not None:
            qd["apple"] = PlatformQuote(
                sku_id=item.sku_id,
                platform="apple",
                status="ok",
                fetched_at="2026-12-19 10:18",
                url=g.get("appleOfficialUrl"),
                total_price=g["appleOfficialTotal"],
                packs=1,
                in_stock=True,
                verified=True,
            )
        quotes_by_sku[item.sku_id] = qd
        history_by_sku[item.sku_id] = g.get("history", [])

    payload = evaluate_daily(items, quotes_by_sku, history_by_sku, "2026-12-19", "2026-12-19 10:18")
    assert len(payload.deals) == 3
    assert len(payload.reverse) == 0
    assert len(payload.claw) == 1
    assert len(payload.candidates) == 18
    assert payload.claw[0]["brand"] == "glico"


def test_select_verification_targets_respects_tiers() -> None:
    items = load_watchlist()
    selected = select_verification_targets(items, {})
    assert len(selected) > 0
    assert len(selected) <= len(items)
