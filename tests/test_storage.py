"""Stage 0 tests for models, watchlist loading, and SQLite storage."""

from pathlib import Path

from src.models import HistoryPoint, PlatformQuote, RunSummary
from src.storage import PriceStorage
from src.watchlist import load_watchlist


def test_watchlist_seed_loads_all_22_items() -> None:
    items = load_watchlist()
    assert len(items) >= 22
    sku_ids = [i.sku_id for i in items]
    assert len(sku_ids) == len(set(sku_ids))
    assert all(i.brand and i.category and i.threshold_pct > 0 for i in items)


def test_storage_does_not_downgrade_verified_quote(tmp_path: Path) -> None:
    store = PriceStorage(tmp_path / "prices.db")
    verified_q = PlatformQuote(
        sku_id="sku-001",
        platform="coupang",
        status="ok",
        fetched_at="2026-12-19T10:00:00+08:00",
        total_price=988,
        packs=1,
        in_stock=True,
        verified=True,
    )
    blocked_q = PlatformQuote(
        sku_id="sku-001",
        platform="coupang",
        status="blocked",
        fetched_at="2026-12-19T11:00:00+08:00",
        verified=False,
        error="HTTP 403",
    )

    store.save_quote("2026-12-19", verified_q)
    store.save_quote("2026-12-19", blocked_q)

    quotes = store.get_quotes_for_date("2026-12-19")
    assert quotes["sku-001"]["coupang"].verified is True
    assert quotes["sku-001"]["coupang"].total_price == 988


def test_storage_history_ordering_and_no_downgrade(tmp_path: Path) -> None:
    store = PriceStorage(tmp_path / "prices.db")
    store.save_history_point(
        "sku-001",
        HistoryPoint("2026-12-18", 1000, 1290, 1290, 1290, 22.5, True),
    )
    store.save_history_point(
        "sku-001",
        HistoryPoint("2026-12-19", 988, 1290, 999, 999, 1.1, True),
    )
    # Attempt to overwrite 2026-12-19 verified point with unverified estimate
    store.save_history_point(
        "sku-001",
        HistoryPoint("2026-12-19", 800, None, None, None, None, False),
    )

    history = store.get_history("sku-001", limit=30)
    assert [p["runDate"] for p in history] == ["2026-12-18", "2026-12-19"]
    assert history[-1]["coupangPer"] == 988
    assert history[-1]["verified"] is True


def test_storage_exports_history_and_last_verified_quotes(tmp_path: Path) -> None:
    store = PriceStorage(tmp_path / "prices.db")
    store.save_history_point(
        "sku-001",
        HistoryPoint("2026-12-18", 1000, 1290, 1290, 1290, 22.5, True),
    )
    store.save_quote(
        "2026-12-18",
        PlatformQuote(
            sku_id="sku-001",
            platform="coupang",
            status="ok",
            fetched_at="2026-12-18T10:00:00+08:00",
            total_price=1000,
            packs=1,
            in_stock=True,
            verified=True,
        ),
    )
    store.save_quote(
        "2026-12-19",
        PlatformQuote(
            sku_id="sku-001",
            platform="coupang",
            status="blocked",
            fetched_at="2026-12-19T10:00:00+08:00",
            verified=False,
            error="HTTP 403",
        ),
    )

    exported = store.export_history_by_sku(limit=30)
    assert exported["sku-001"][0]["runDate"] == "2026-12-18"
    last_verified = store.get_last_verified_quotes()
    assert len(last_verified) == 1
    assert last_verified[0]["runDate"] == "2026-12-18"
    assert last_verified[0]["total_price"] == 1000
    assert store.has_history() is True


def test_storage_run_summary(tmp_path: Path) -> None:
    store = PriceStorage(tmp_path / "prices.db")
    summary = RunSummary(
        run_date="2026-12-19",
        run_timestamp="2026-12-19 10:18",
        total_scanned=22,
        total_tracked=22,
        deals_count=3,
    )
    store.save_run_summary(summary)
    latest = store.get_latest_run_summary()
    assert latest is not None
    assert latest["deals_count"] == 3
