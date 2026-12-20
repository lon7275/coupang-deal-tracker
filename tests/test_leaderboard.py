"""Tests for PChome v4.3 search fallback, Apple variant matching, and leaderboard."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from src.fetchers.apple import _parse_retail_price
from src.fetchers.pchome_search import PChomeSearchFetcher, extract_pack_count
from src.leaderboard import evaluate_leaderboard, render_leaderboard_html
from src.models import PlatformQuote, WatchItem


def test_apple_variant_matching_picks_closest_to_reference() -> None:
    html = """
    <script type="application/ld+json">
    {"@type":"Product","offers":[
      {"price":"1290"},
      {"price":"1790"}
    ]}
    </script>
    """
    assert _parse_retail_price(html, min_price=500.0, reference_price=1790.0) == 1790.0
    assert _parse_retail_price(html, min_price=500.0, reference_price=1290.0) == 1290.0


def test_pchome_search_filters_noise_and_extracts_packs() -> None:
    assert extract_pack_count("Lay's 樂事 洋芋片系列 12包/箱裝") == 12
    assert extract_pack_count("義美 小泡芙 57g*12包") == 12
    assert extract_pack_count("可口奶滋 小瓜呆脆笛酥 3入/盒 54g") == 3
    assert extract_pack_count("Glico 格力高 PRETZ 8袋入") == 8

    item = WatchItem(
        sku_id="s1",
        title="Apple AirPods Pro 3 標準版 白色",
        brand="Apple",
        flavor="AirPods Pro 3 標準版 白色",
        category="Apple 生態",
        threshold_pct=10,
        apple_official_total=7490,
        seed_coupang_total=6250,
    )
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "Prods": [
            {"Id": "NOISE-1", "Name": "Apple AirPods Pro 3 矽膠保護殼", "Price": 490},
            {"Id": "GOOD-1", "Name": "Apple 蘋果 AirPods Pro 3", "Price": 6974},
            {"Id": "GOOD-2", "Name": "Apple 蘋果 AirPods Pro 3 公司貨", "Price": 7430},
        ]
    }
    session.get.return_value = resp

    q = PChomeSearchFetcher(session=session).search_market_quote(item)
    assert q.status == "ok"
    assert q.verified is True
    assert q.total_price == 6974.0
    assert q.url == "https://24h.pchome.com.tw/prod/GOOD-1"


def test_leaderboard_ranks_by_gap_and_renders_all_items(tmp_path: Path) -> None:
    it_big = WatchItem(
        sku_id="b1",
        title="樂事 原味 34g 12包",
        brand="樂事",
        flavor="原味",
        category="洋芋片",
        threshold_pct=15,
        coupang_packs=12,
        grams=34,
        seed_coupang_total=146,
    )
    it_mid = WatchItem(
        sku_id="m1",
        title="Apple MagSafe 2m",
        brand="Apple",
        flavor="MagSafe 2 公尺",
        category="Apple 生態",
        threshold_pct=10,
        apple_official_total=1790,
        seed_coupang_total=1383,
    )
    it_rev = WatchItem(
        sku_id="r1",
        title="脆笛酥 5盒",
        brand="可口",
        flavor="草莓",
        category="餅乾",
        threshold_pct=10,
        coupang_packs=5,
        grams=54,
        seed_coupang_total=105,
    )

    quotes = {
        "b1": {
            "pchome": PlatformQuote("b1", "pchome", "ok", "2026-12-19T22:00:00+08:00", total_price=239, packs=12, in_stock=True, verified=True),
        },
        "m1": {
            "apple": PlatformQuote("m1", "apple", "ok", "2026-12-19T22:00:00+08:00", total_price=1790, packs=1, in_stock=True, verified=True),
        },
        "r1": {
            "pchome": PlatformQuote("r1", "pchome", "ok", "2026-12-19T22:00:00+08:00", total_price=39, packs=3, in_stock=True, verified=True),
        },
    }

    board = evaluate_leaderboard([it_rev, it_mid, it_big], quotes, {}, "2026-12-19", "2026-12-19 22:30")
    assert [r["skuId"] for r in board["items"]] == ["b1", "m1", "r1"]
    assert board["items"][0]["tier"] == "hot"
    assert board["items"][0]["gapPct"] == 38.9
    assert board["items"][1]["gapPct"] == 22.7
    assert board["items"][2]["tier"] == "reverse"
    assert board["items"][2]["gapPct"] < 0
    assert board["summary"]["live_market_count"] == 3

    out = render_leaderboard_html(board, tmp_path / "index.html")
    rendered = out.read_text(encoding="utf-8")
    assert "熱門商品市價價差排行" in rendered
    assert "var BOARD = {" in rendered
    assert "{{" not in rendered
    assert "只顯示酷澎比市面" in rendered
    assert "function isCheaper(r)" in rendered
    assert "列出 2 款酷澎比較便宜" in rendered


def test_leaderboard_prefers_last_verified_history_over_unverified_seed() -> None:
    """Unverified aggregator outlier (e.g. NT$9/pack = 108) must NOT override verified history (NT$30/pack = 360)."""
    item = WatchItem(
        sku_id="p1",
        title="義美 小泡芙 香濃牛奶 57g 12包",
        brand="義美",
        flavor="小泡芙 香濃牛奶",
        category="餅乾",
        threshold_pct=10,
        coupang_packs=12,
        grams=57,
        seed_coupang_total=108,  # corrupted unverified estimate
    )
    history = {
        "p1": [
            {"runDate": "2026-12-18", "coupangPer": 30.0, "verified": True},
            {"runDate": "2026-12-19", "coupangPer": 9.0, "verified": False},
        ]
    }
    quotes = {
        "p1": {
            "coupang": PlatformQuote("p1", "coupang", "blocked", "2026-12-19T22:00:00+08:00", verified=False),
            "pchome": PlatformQuote("p1", "pchome", "ok", "2026-12-19T22:00:00+08:00", total_price=520, packs=12, in_stock=True, verified=True),
        }
    }
    board = evaluate_leaderboard([item], quotes, history, "2026-12-19", "2026-12-19 22:55")
    row = board["items"][0]
    assert row["coupangSourceKind"] == "history_verified"
    assert row["coupangRefDate"] == "2026-12-18"
    assert row["coupangPer"] == 30.0
    assert row["coupangTotal"] == 360.0
    # (43.33 - 30) / 43.33 = 30.8%, NOT fake 79.2%
    assert row["gapPct"] == 30.8


def test_leaderboard_uses_verified_pchome_price_when_qty_zero() -> None:
    """Qty 0 with a locked-SKU regular price must stay a live market quote."""
    item = WatchItem(
        sku_id="sku-052-dbbae2d2",
        title="Apple 蘋果 iPad Pro M5 11吋 256G LTE",
        brand="Apple",
        flavor="iPad Pro M5 11吋 256GB LTE",
        category="iPad",
        threshold_pct=10,
        pchome_url="https://24h.pchome.com.tw/prod/DYAJBU-1900K7S8Y",
        pchome_packs=1,
        seed_pchome_total=45900,
        seed_coupang_total=None,
    )
    quotes = {
        "sku-052-dbbae2d2": {
            "pchome": PlatformQuote(
                "sku-052-dbbae2d2",
                "pchome",
                "oos",
                "2026-12-20T19:00:00+08:00",
                url="https://24h.pchome.com.tw/prod/DYAJBU-1900K7S8Y",
                total_price=46900,
                packs=1,
                in_stock=False,
                verified=True,
                raw_title="Apple iPad Pro M5 11吋 256G LTE",
            ),
        }
    }
    board = evaluate_leaderboard([item], quotes, {}, "2026-12-20", "2026-12-20 19:10")
    row = board["items"][0]
    assert row["pchomeTotal"] == 46900.0
    assert row["pchomeLive"] is True
    assert row["pchomeOos"] is False
    assert row["marketLive"] is True
    assert row["marketPer"] == 46900.0
    assert board["summary"]["live_market_count"] == 1
