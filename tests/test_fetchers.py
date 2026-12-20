"""Unit tests for platform fetchers, manual import, and orchestrator."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.fetchers.apple import AppleOfficialFetcher, _parse_retail_price
from src.fetchers.coupang import CoupangFetcher
from src.fetchers.manual_import import export_manual_template, load_manual_quotes
from src.fetchers.momo import MomoFetcher
from src.fetchers.orchestrator import fetch_all_quotes
from src.fetchers.pchome import (
    PChomeFetcher,
    extract_pchome_prod_id,
    parse_jsonp_payload,
)
from src.models import WatchItem


def _item(**overrides) -> WatchItem:
    base = {
        "sku_id": "sku-test",
        "title": "Test Product",
        "brand": "Brand",
        "flavor": "Flavor",
        "category": "餅乾",
        "threshold_pct": 10.0,
        "coupang_url": "https://www.tw.coupang.com/products/1",
        "coupang_packs": 1,
        "momo_url": "https://www.momoshop.com.tw/product/123",
        "momo_packs": 1,
        "pchome_url": "https://24h.pchome.com.tw/prod/DBACVN-A900K0MK1",
        "pchome_packs": 2,
        "apple_official_url": "https://www.apple.com/tw/shop/product/foo",
        "apple_official_total": 1790,
    }
    base.update(overrides)
    return WatchItem.from_dict(base)


# --- PChome helpers ---


def test_extract_pchome_prod_id() -> None:
    url = "https://24h.pchome.com.tw/prod/DBACVN-A900K0MK1?foo=1"
    assert extract_pchome_prod_id(url) == "DBACVN-A900K0MK1"


def test_parse_jsonp_payload_roundtrip() -> None:
    inner = {"Name": "Snack", "Price": {"P": 520}, "Qty": 3}
    text = f"jsonp_prod({json.dumps(inner)})"
    assert parse_jsonp_payload(text) == inner


def test_parse_jsonp_try_wrapper_and_nested_id() -> None:
    inner = {
        "DYAJD2-A900J8EMG-000": {
            "Name": "MagSafe",
            "Price": {"P": 1790},
            "Qty": 20,
        }
    }
    text = f"try{{jsonp_prod({json.dumps(inner)});}}catch(e){{}}"
    parsed = parse_jsonp_payload(text)
    assert parsed["Name"] == "MagSafe"
    assert parsed["Price"]["P"] == 1790
    assert parsed["Qty"] == 20


def test_pchome_fetcher_skipped_without_url() -> None:
    q = PChomeFetcher().fetch(_item(pchome_url=None))
    assert q.status == "skipped"
    assert q.platform == "pchome"


def test_pchome_fetcher_in_stock() -> None:
    session = MagicMock()
    resp = MagicMock(status_code=200)
    resp.text = 'jsonp_prod({"Name":"餅乾組","Price":{"P":520},"Qty":5})'
    session.get.return_value = resp
    q = PChomeFetcher(session).fetch(_item())
    assert q.status == "ok"
    assert q.verified is True
    assert q.total_price == 520
    assert q.in_stock is True
    assert q.packs == 2
    assert q.raw_title == "餅乾組"


def test_pchome_fetcher_oos() -> None:
    session = MagicMock()
    resp = MagicMock(status_code=200)
    resp.text = 'jsonp_prod({"Name":"Sold","Price":{"P":99},"Qty":0})'
    session.get.return_value = resp
    q = PChomeFetcher(session).fetch(_item())
    assert q.status == "oos"
    assert q.in_stock is False
    assert q.verified is True
    assert q.total_price == 99


def test_pchome_fetcher_malformed_jsonp() -> None:
    session = MagicMock()
    resp = MagicMock(status_code=200)
    resp.text = "jsonp_prod(not-json)"
    session.get.return_value = resp
    q = PChomeFetcher(session).fetch(_item())
    assert q.status == "error"
    assert "Malformed" in (q.error or "")


# --- Apple ---


def test_apple_ignores_installment_prices() -> None:
    html = """
    <html><body>
    <script type="application/ld+json">
    {"@type":"Product","offers":{"@type":"Offer","price":"149"}}
    </script>
    <script type="application/ld+json">
    {"@type":"Product","offers":{"@type":"Offer","price":"1790"}}
    </script>
  <p>NT$149/月</p>
  </body></html>
    """
    price = _parse_retail_price(html, min_price=895.0)
    assert price == 1790.0


def test_apple_fetcher_parses_ld_json() -> None:
    html = """
    <script type="application/ld+json">
    {"@type":"Product","name":"MagSafe","offers":{"price":1790}}
    </script>
    """
    session = MagicMock()
    resp = MagicMock(status_code=200, text=html)
    session.get.return_value = resp
    q = AppleOfficialFetcher(session).fetch(_item())
    assert q.status == "ok"
    assert q.total_price == 1790
    assert q.verified is True


def test_apple_fetcher_skipped() -> None:
    q = AppleOfficialFetcher().fetch(_item(apple_official_url=None))
    assert q.status == "skipped"


# --- Momo ---


MOMO_OK_HTML = """
<html><head><title>momo商品</title></head><body>
<meta property="product:price:amount" content="1750" />
<script type="application/json">{"goodsRating":4.8,"ratingCount":512,"isSoldOut":false}</script>
<span>自營</span>
</body></html>
"""


def test_momo_fetcher_parses_200() -> None:
    session = MagicMock()
    session.get.return_value = MagicMock(status_code=200, text=MOMO_OK_HTML)
    q = MomoFetcher(session).fetch(_item())
    assert q.status == "ok"
    assert q.total_price == 1750
    assert q.rating == 4.8
    assert q.review_count == 512
    assert q.verified is True


def test_momo_fetcher_blocked_403() -> None:
    session = MagicMock()
    session.get.return_value = MagicMock(
        status_code=403,
        text="<html>Access Denied</html>",
    )
    q = MomoFetcher(session).fetch(_item())
    assert q.status == "blocked"
    assert q.verified is False
    assert "403" in (q.error or "")


# --- Coupang ---


COUPANG_OK_HTML = """
<html><head><title>Coupang item</title></head><body>
<script type="application/json">
{"originalPrice":1500,"salePrice":1383,"wowPrice":1200,"ratingAverage":4.6,"ratingCount":88}
</script>
<span>酷澎自營</span>
</body></html>
"""


def test_coupang_fetcher_parses_200() -> None:
    session = MagicMock()
    session.get.return_value = MagicMock(status_code=200, text=COUPANG_OK_HTML)
    q = CoupangFetcher(session).fetch(_item())
    assert q.status == "ok"
    assert q.total_price == 1500
    assert q.wow_total == 1200
    assert q.rating == 4.6
    assert q.review_count == 88
    assert q.verified is True


def test_coupang_fetcher_blocked() -> None:
    session = MagicMock()
    session.get.return_value = MagicMock(
        status_code=403,
        text="Access Denied - Akamai",
    )
    q = CoupangFetcher(session).fetch(_item())
    assert q.status == "blocked"
    assert q.verified is False


# --- Manual import ---


def test_load_manual_quotes_validates(tmp_path: Path) -> None:
    path = tmp_path / "manual.json"
    path.write_text(
        json.dumps(
            [
                {
                    "sku_id": "sku-test",
                    "platform": "coupang",
                    "total_price": 999,
                    "in_stock": True,
                    "verified": True,
                    "status": "ok",
                    "fetched_at": "2026-12-19T10:00:00+08:00",
                }
            ]
        ),
        encoding="utf-8",
    )
    quotes = load_manual_quotes(path)
    assert len(quotes) == 1
    assert quotes[0].total_price == 999
    assert quotes[0].verified is True


def test_load_manual_quotes_missing_field(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps([{"sku_id": "x", "platform": "momo"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="total_price"):
        load_manual_quotes(path)


def test_export_manual_template(tmp_path: Path) -> None:
    item = _item()
    out = tmp_path / "template.json"
    export_manual_template([item], out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "quotes" in data
    platforms = {q["platform"] for q in data["quotes"]}
    assert platforms == {"coupang", "momo", "pchome"}


def test_manual_template_round_trip_loads_with_note_field(tmp_path: Path) -> None:
    item = _item()
    out = tmp_path / "template.json"
    export_manual_template([item], out)
    data = json.loads(out.read_text(encoding="utf-8"))
    for quote in data["quotes"]:
        quote["total_price"] = 1234
        quote["fetched_at"] = "2026-12-19T10:00:00+08:00"
    out.write_text(json.dumps(data), encoding="utf-8")
    quotes = load_manual_quotes(out)
    assert len(quotes) == 3
    coupang_q = next(q for q in quotes if q.platform == "coupang")
    assert coupang_q.total_price == 1234
    assert coupang_q.verified is True


# --- Orchestrator ---


def test_orchestrator_merge_manual_over_blocked(tmp_path: Path) -> None:
    item = _item()
    manual = tmp_path / "manual.json"
    manual.write_text(
        json.dumps(
            {
                "quotes": [
                    {
                        "sku_id": item.sku_id,
                        "platform": "coupang",
                        "status": "ok",
                        "fetched_at": "2026-12-19T10:00:00+08:00",
                        "total_price": 1111,
                        "packs": 1,
                        "in_stock": True,
                        "verified": True,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    with patch("src.fetchers.orchestrator.CoupangFetcher") as coupang_cls, patch(
        "src.fetchers.orchestrator.MomoFetcher"
    ) as momo_cls, patch(
        "src.fetchers.orchestrator.PChomeFetcher"
    ) as pchome_cls, patch(
        "src.fetchers.orchestrator.AppleOfficialFetcher"
    ) as apple_cls:
        blocked = type(
            "Q",
            (),
            {
                "sku_id": item.sku_id,
                "platform": "coupang",
                "status": "blocked",
                "fetched_at": "t",
                "verified": False,
                "error": "HTTP 403",
            },
        )()
        from src.models import PlatformQuote

        blocked = PlatformQuote(
            sku_id=item.sku_id,
            platform="coupang",
            status="blocked",
            fetched_at="2026-12-19T10:00:00+08:00",
            verified=False,
            error="HTTP 403",
        )
        ok_skip = PlatformQuote(
            sku_id=item.sku_id,
            platform="momo",
            status="skipped",
            fetched_at="2026-12-19T10:00:00+08:00",
            verified=False,
        )

        def make_fetcher(platform: str, default_q):
            inst = MagicMock()
            inst.fetch.return_value = default_q
            return inst

        coupang_cls.return_value = make_fetcher("coupang", blocked)
        momo_cls.return_value = make_fetcher("momo", ok_skip)
        pchome_cls.return_value = make_fetcher(
            "pchome",
            PlatformQuote(
                sku_id=item.sku_id,
                platform="pchome",
                status="ok",
                fetched_at="t",
                total_price=1,
                verified=True,
                in_stock=True,
            ),
        )
        apple_cls.return_value = make_fetcher(
            "apple",
            PlatformQuote(
                sku_id=item.sku_id,
                platform="apple",
                status="skipped",
                fetched_at="t",
                verified=False,
            ),
        )

        result = fetch_all_quotes(
            [item],
            manual_quotes_path=manual,
            delay_seconds=0,
        )
        cq = result[item.sku_id]["coupang"]
        assert cq.status == "ok"
        assert cq.total_price == 1111
        assert cq.verified is True


def test_orchestrator_target_sku_skips_others() -> None:
    item_a = _item(sku_id="sku-a")
    item_b = _item(sku_id="sku-b")
    with patch("src.fetchers.orchestrator.CoupangFetcher") as coupang_cls:
        inst = MagicMock()
        inst.fetch.return_value = MagicMock(status="ok")
        coupang_cls.return_value = inst
        with patch("src.fetchers.orchestrator.MomoFetcher") as m, patch(
            "src.fetchers.orchestrator.PChomeFetcher"
        ) as p, patch("src.fetchers.orchestrator.AppleOfficialFetcher") as a:
            for cls in (m, p, a):
                mock = MagicMock()
                mock.fetch.return_value = MagicMock(status="ok")
                cls.return_value = mock
            result = fetch_all_quotes(
                [item_a, item_b],
                target_sku_ids={"sku-a"},
                delay_seconds=0,
            )
    assert result["sku-b"]["coupang"].status == "skipped"
    assert inst.fetch.call_count == 1


def test_orchestrator_manual_applies_when_sku_not_targeted(tmp_path: Path) -> None:
    item_a = _item(sku_id="sku-a")
    item_b = _item(sku_id="sku-b")
    manual = tmp_path / "manual.json"
    manual.write_text(
        json.dumps(
            {
                "quotes": [
                    {
                        "sku_id": "sku-b",
                        "platform": "coupang",
                        "status": "ok",
                        "fetched_at": "2026-12-19T10:00:00+08:00",
                        "total_price": 2222,
                        "packs": 1,
                        "in_stock": True,
                        "verified": True,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with patch("src.fetchers.orchestrator.CoupangFetcher") as coupang_cls:
        inst = MagicMock()
        inst.fetch.return_value = MagicMock(status="ok")
        coupang_cls.return_value = inst
        with patch("src.fetchers.orchestrator.MomoFetcher") as m, patch(
            "src.fetchers.orchestrator.PChomeFetcher"
        ) as p, patch("src.fetchers.orchestrator.AppleOfficialFetcher") as a:
            for cls in (m, p, a):
                mock = MagicMock()
                mock.fetch.return_value = MagicMock(status="ok")
                cls.return_value = mock
            result = fetch_all_quotes(
                [item_a, item_b],
                target_sku_ids={"sku-a"},
                manual_quotes_path=manual,
                delay_seconds=0,
            )
    b_coupang = result["sku-b"]["coupang"]
    assert b_coupang.status == "ok"
    assert b_coupang.total_price == 2222
    assert b_coupang.verified is True
    assert inst.fetch.call_count == 1