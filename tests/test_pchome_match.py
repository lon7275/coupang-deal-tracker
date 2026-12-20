"""PChome locked-SKU quotes and 3C search matching for 2026-12-20 mismatches."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from src.fetchers.orchestrator import fetch_all_quotes, should_fallback_pchome_search
from src.fetchers.pchome import PChomeFetcher
from src.fetchers.pchome_search import PChomeSearchFetcher, _is_relevant_listing
from src.models import PlatformQuote, WatchItem


def _watch(**overrides) -> WatchItem:
    base = {
        "sku_id": "sku-test",
        "title": "Test Product",
        "brand": "Brand",
        "flavor": "Flavor",
        "category": "餅乾",
        "threshold_pct": 10.0,
        "pchome_packs": 1,
    }
    base.update(overrides)
    return WatchItem.from_dict(base)


IPAD_PRO_11_LTE = _watch(
    sku_id="sku-052-dbbae2d2",
    title="Apple 蘋果 iPad Pro M5 11吋 256G LTE",
    brand="Apple",
    flavor="iPad Pro M5 11吋 256GB LTE",
    category="iPad",
    threshold_pct=10,
    pchome_url="https://24h.pchome.com.tw/prod/DYAJBU-1900K7S8Y",
    seed_pchome_total=45900,
)

IPAD_PRO_13_WIFI = _watch(
    sku_id="sku-053-5a107b69",
    title="Apple 蘋果 iPad Pro M5 13吋 256G WiFi",
    brand="Apple",
    flavor="iPad Pro M5 13吋 256GB Wi-Fi",
    category="iPad",
    threshold_pct=10,
    pchome_url="https://24h.pchome.com.tw/prod/DYAJBY-1900K7SD4",
    seed_pchome_total=49900,
)

IPHONE_18_PRO = _watch(
    sku_id="sku-056-26841031",
    title="Apple 蘋果 iPhone 18 Pro (256GB)",
    brand="Apple",
    flavor="iPhone 18 Pro 256GB",
    category="iPhone",
    threshold_pct=10,
    pchome_url="https://24h.pchome.com.tw/prod/DYAJNZ-A900KFJI9",
    seed_pchome_total=43400,
)

IPAD_MINI_256 = _watch(
    sku_id="sku-050-dca79ba2",
    title="Apple 蘋果 iPad mini (A20 Pro) 8.5吋 256GB WiFi",
    brand="Apple",
    flavor="iPad mini (A20 Pro) 8.5吋 256GB Wi-Fi",
    category="iPad",
    threshold_pct=10,
    pchome_url="https://24h.pchome.com.tw/prod/DYAJK6-1900KMRXP",
    seed_pchome_total=26400,
)

GARMIN_265 = _watch(
    sku_id="sku-067-caa01a43",
    title="GARMIN Forerunner 265 GPS智慧跑錶",
    brand="Garmin",
    flavor="Forerunner 265 GPS 智慧跑錶",
    category="電腦周邊",
    threshold_pct=15,
    pchome_url="https://24h.pchome.com.tw/prod/DXAO6O-A900G40SO",
    seed_pchome_total=14990,
)

IPHONE_16_PRO_REFurb = {
    "Id": "DYAJ2M-A900JANUE",
    "Name": "Apple iPhone 16 Pro 256GB",
    "Price": 22900,
}
IPHONE_16_PRO_NAMED_REFurb = {
    "Id": "DYAJ2M-A900JANUE",
    "Name": "【福利品】Apple iPhone 16 Pro 256GB",
    "Price": 22900,
}


def _search_quote(item: WatchItem, prods: list[dict]) -> object:
    session = MagicMock()
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"Prods": prods}
    session.get.return_value = resp
    return PChomeSearchFetcher(session=session).search_market_quote(item)


def test_pchome_fetcher_keeps_regular_price_when_qty_zero() -> None:
    session = MagicMock()
    resp = MagicMock(status_code=200)
    resp.text = (
        'jsonp_prod({"Name":"Apple iPad Pro M5 11吋 256GB LTE",'
        '"Price":{"P":45900},"Qty":0})'
    )
    session.get.return_value = resp
    quote = PChomeFetcher(session).fetch(IPAD_PRO_11_LTE)
    assert quote.status == "oos"
    assert quote.in_stock is False
    assert quote.total_price == 45900
    assert quote.verified is True
    assert quote.url == IPAD_PRO_11_LTE.pchome_url


def test_fallback_skipped_when_locked_sku_has_price_even_if_qty_zero() -> None:
    quote = PlatformQuote(
        sku_id=IPAD_PRO_11_LTE.sku_id,
        platform="pchome",
        status="oos",
        fetched_at="2026-12-20T10:00:00+08:00",
        url=IPAD_PRO_11_LTE.pchome_url,
        total_price=45900,
        in_stock=False,
        verified=True,
    )
    assert should_fallback_pchome_search(IPAD_PRO_11_LTE, quote) is False


def test_fallback_allowed_when_locked_url_missing_404_or_priceless() -> None:
    missing = _watch(sku_id="no-url", pchome_url=None, category="iPad", brand="Apple")
    skipped = PlatformQuote(
        sku_id="no-url",
        platform="pchome",
        status="skipped",
        fetched_at="t",
        verified=False,
    )
    gone = PlatformQuote(
        sku_id=IPAD_PRO_11_LTE.sku_id,
        platform="pchome",
        status="not_found",
        fetched_at="t",
        url=IPAD_PRO_11_LTE.pchome_url,
        verified=False,
        error="HTTP 404",
    )
    priceless = PlatformQuote(
        sku_id=IPAD_PRO_11_LTE.sku_id,
        platform="pchome",
        status="oos",
        fetched_at="t",
        url=IPAD_PRO_11_LTE.pchome_url,
        total_price=None,
        in_stock=False,
        verified=True,
    )
    assert should_fallback_pchome_search(missing, skipped) is True
    assert should_fallback_pchome_search(IPAD_PRO_11_LTE, gone) is True
    assert should_fallback_pchome_search(IPAD_PRO_11_LTE, priceless) is True


def _stub_other_platforms(item: WatchItem):
    skip = PlatformQuote(
        sku_id=item.sku_id,
        platform="coupang",
        status="skipped",
        fetched_at="t",
        verified=False,
    )
    return skip


def test_orchestrator_keeps_locked_oos_sku_instead_of_cheaper_search_hit() -> None:
    item = IPAD_PRO_11_LTE
    locked = PlatformQuote(
        sku_id=item.sku_id,
        platform="pchome",
        status="oos",
        fetched_at="2026-12-20T10:00:00+08:00",
        url=item.pchome_url,
        total_price=45900,
        packs=1,
        in_stock=False,
        verified=True,
        raw_title="Apple iPad Pro M5 11吋 256GB LTE",
    )
    search_hit = PlatformQuote(
        sku_id=item.sku_id,
        platform="pchome",
        status="ok",
        fetched_at="2026-12-20T10:00:00+08:00",
        url="https://24h.pchome.com.tw/prod/DYAJ2M-A900JANUE",
        total_price=22900,
        packs=1,
        in_stock=True,
        verified=True,
        raw_title="Apple iPhone 16 Pro 256GB",
    )
    skipped = _stub_other_platforms(item)

    with patch("src.fetchers.orchestrator.CoupangFetcher") as coupang_cls, patch(
        "src.fetchers.orchestrator.MomoFetcher"
    ) as momo_cls, patch(
        "src.fetchers.orchestrator.PChomeFetcher"
    ) as pchome_cls, patch(
        "src.fetchers.orchestrator.AppleOfficialFetcher"
    ) as apple_cls, patch(
        "src.fetchers.orchestrator.PChomeSearchFetcher"
    ) as search_cls:
        for cls in (coupang_cls, momo_cls, apple_cls):
            inst = MagicMock()
            inst.fetch.return_value = skipped
            cls.return_value = inst
        pchome_inst = MagicMock()
        pchome_inst.fetch.return_value = locked
        pchome_cls.return_value = pchome_inst
        search_inst = MagicMock()
        search_inst.search_market_quote.return_value = search_hit
        search_cls.return_value = search_inst

        result = fetch_all_quotes([item], delay_seconds=0)
        quote = result[item.sku_id]["pchome"]
        assert quote.url == item.pchome_url
        assert quote.total_price == 45900
        assert quote.status == "oos"
        assert quote.in_stock is False
        search_inst.search_market_quote.assert_not_called()


def test_orchestrator_searches_when_locked_url_404() -> None:
    item = IPAD_PRO_11_LTE
    missing = PlatformQuote(
        sku_id=item.sku_id,
        platform="pchome",
        status="not_found",
        fetched_at="t",
        url=item.pchome_url,
        verified=False,
        error="HTTP 404",
    )
    found = PlatformQuote(
        sku_id=item.sku_id,
        platform="pchome",
        status="ok",
        fetched_at="t",
        url="https://24h.pchome.com.tw/prod/DYAJBU-1900K7S8Y",
        total_price=44900,
        packs=1,
        in_stock=True,
        verified=True,
        raw_title="Apple iPad Pro M5 11吋 256GB LTE",
    )
    skipped = _stub_other_platforms(item)
    with patch("src.fetchers.orchestrator.CoupangFetcher") as coupang_cls, patch(
        "src.fetchers.orchestrator.MomoFetcher"
    ) as momo_cls, patch(
        "src.fetchers.orchestrator.PChomeFetcher"
    ) as pchome_cls, patch(
        "src.fetchers.orchestrator.AppleOfficialFetcher"
    ) as apple_cls, patch(
        "src.fetchers.orchestrator.PChomeSearchFetcher"
    ) as search_cls:
        for cls in (coupang_cls, momo_cls, apple_cls):
            inst = MagicMock()
            inst.fetch.return_value = skipped
            cls.return_value = inst
        pchome_inst = MagicMock()
        pchome_inst.fetch.return_value = missing
        pchome_cls.return_value = pchome_inst
        search_inst = MagicMock()
        search_inst.search_market_quote.return_value = found
        search_cls.return_value = search_inst

        result = fetch_all_quotes([item], delay_seconds=0)
        quote = result[item.sku_id]["pchome"]
        assert quote.total_price == 44900
        search_inst.search_market_quote.assert_called_once()


def test_search_rejects_2026_12_20_mismatch_listings() -> None:
    cases = [
        (IPAD_PRO_11_LTE, IPHONE_16_PRO_REFurb),
        (IPAD_PRO_11_LTE, IPHONE_16_PRO_NAMED_REFurb),
        (IPAD_PRO_13_WIFI, IPHONE_16_PRO_REFurb),
        (IPHONE_18_PRO, IPHONE_16_PRO_REFurb),
        (
            IPAD_MINI_256,
            {
                "Id": "DYAJK5-1900KMQXP",
                "Name": "Apple iPad mini (A20 Pro) 8.5吋 128GB Wi-Fi",
                "Price": 22900,
            },
        ),
        (
            GARMIN_265,
            {
                "Id": "DXAO7A-A900K0FNL",
                "Name": "GARMIN Forerunner 55 GPS智慧跑錶",
                "Price": 7990,
            },
        ),
    ]
    for item, prod in cases:
        ok, _, _ = _is_relevant_listing(item, prod)
        assert ok is False, f"{item.sku_id} should reject {prod['Id']} / {prod['Name']}"
        quote = _search_quote(item, [prod])
        assert quote.status == "not_found"
        assert quote.url == item.pchome_url


def test_search_accepts_same_spec_3c_listings() -> None:
    cases = [
        (
            IPAD_PRO_11_LTE,
            {
                "Id": "DYAJBU-1900K7S8Y",
                "Name": "Apple iPad Pro M5 11吋 256GB Wi-Fi + 行動網路",
                "Price": 45900,
            },
        ),
        (
            IPAD_PRO_13_WIFI,
            {
                "Id": "DYAJBY-1900K7SD4",
                "Name": "Apple iPad Pro M5 13吋 256GB Wi-Fi",
                "Price": 49900,
            },
        ),
        (
            IPHONE_18_PRO,
            {
                "Id": "DYAJNZ-A900KFJI9",
                "Name": "Apple iPhone 18 Pro 256GB",
                "Price": 43400,
            },
        ),
        (
            IPAD_MINI_256,
            {
                "Id": "DYAJK6-1900KMRXP",
                "Name": "Apple iPad mini (A20 Pro) 8.5吋 256GB Wi-Fi",
                "Price": 26400,
            },
        ),
        (
            GARMIN_265,
            {
                "Id": "DXAO6O-A900G40SO",
                "Name": "GARMIN Forerunner 265 GPS智慧跑錶",
                "Price": 14990,
            },
        ),
    ]
    for item, prod in cases:
        ok, _, _ = _is_relevant_listing(item, prod)
        assert ok is True, f"{item.sku_id} should accept {prod['Name']}"
        quote = _search_quote(item, [IPHONE_16_PRO_REFurb, prod])
        assert quote.status == "ok"
        assert quote.total_price == float(prod["Price"])
        assert quote.url == f"https://24h.pchome.com.tw/prod/{prod['Id']}"


def test_search_rejects_wifi_lte_and_size_mismatches() -> None:
    wifi_hit = {
        "Id": "WIFI-11",
        "Name": "Apple iPad Pro M5 11吋 256GB Wi-Fi",
        "Price": 39900,
    }
    lte_13 = {
        "Id": "LTE-13",
        "Name": "Apple iPad Pro M5 13吋 256GB LTE",
        "Price": 52900,
    }
    assert _is_relevant_listing(IPAD_PRO_11_LTE, wifi_hit)[0] is False
    assert _is_relevant_listing(IPAD_PRO_13_WIFI, lte_13)[0] is False
    assert _is_relevant_listing(IPAD_PRO_11_LTE, lte_13)[0] is False
