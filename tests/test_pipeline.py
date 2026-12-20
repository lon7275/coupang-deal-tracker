"""End-to-end offline pipeline tests including strict anti-blank guardrail."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.run_daily import run_pipeline
from src.storage import PriceStorage
from src.watchlist import load_watchlist


def test_run_pipeline_offline_generates_valid_static_site(tmp_path: Path) -> None:
    db_path = tmp_path / "prices.db"
    out_html = tmp_path / "docs" / "index.html"
    out_json = tmp_path / "docs" / "data.json"
    report_path = tmp_path / "last_run_report.json"
    history_path = tmp_path / "price_history.json"
    tpl_export = tmp_path / "manual_template.json"

    report = run_pipeline(
        db_path=db_path,
        output_html=out_html,
        output_json=out_json,
        report_path=report_path,
        history_path=history_path,
        manual_quotes_path=None,
        export_template_path=tpl_export,
        offline=True,
    )

    assert report["skipped_overwrite"] is False
    assert out_html.is_file()
    assert out_json.is_file()
    assert (out_html.parent / ".nojekyll").is_file()
    assert tpl_export.is_file()
    html_text = out_html.read_text(encoding="utf-8")
    assert "var BOARD = {" in html_text
    assert "{{" not in html_text
    assert report["bootstrapped_history_points"] > 0
    assert history_path.is_file()


def test_run_pipeline_offline_applies_manual_quotes(tmp_path: Path) -> None:
    manual = tmp_path / "manual.json"
    manual.write_text(
        '{"quotes":[{"sku_id":"sku-016-152f17c1","platform":"coupang","total_price":120,"packs":4,"in_stock":true,"verified":true}]}',
        encoding="utf-8",
    )
    out_json = tmp_path / "data.json"
    report = run_pipeline(
        db_path=tmp_path / "prices.db",
        output_html=tmp_path / "index.html",
        output_json=out_json,
        report_path=tmp_path / "report.json",
        history_path=tmp_path / "price_history.json",
        manual_quotes_path=manual,
        offline=True,
    )
    assert report["summary"]["live_coupang_count"] == 1


def test_run_pipeline_runs_when_manual_quotes_file_is_absent(tmp_path: Path) -> None:
    missing_manual = tmp_path / "manual_quotes.json"
    assert not missing_manual.exists()
    report = run_pipeline(
        db_path=tmp_path / "prices.db",
        output_html=tmp_path / "index.html",
        output_json=tmp_path / "data.json",
        report_path=tmp_path / "report.json",
        history_path=tmp_path / "price_history.json",
        manual_quotes_path=missing_manual,
        offline=True,
    )
    assert report["skipped_overwrite"] is False
    assert (tmp_path / "index.html").is_file()


def test_fresh_checkout_without_prices_db_loads_portable_history(tmp_path: Path) -> None:
    sku_id = load_watchlist()[0].sku_id
    history_path = tmp_path / "price_history.json"
    history_path.write_text(
        json.dumps(
            {
                "version": 1,
                "updatedAt": "2026-12-19 23:04",
                "historyBySku": {
                    sku_id: [
                        {
                            "runDate": "2026-12-18",
                            "coupangPer": 24.0,
                            "momoPer": 33.0,
                            "pchomePer": 59.0,
                            "refPer": 33.0,
                            "discountPct": 27.3,
                            "verified": True,
                        },
                        {
                            "runDate": "2026-12-19",
                            "coupangPer": 30.0,
                            "momoPer": 31.0,
                            "pchomePer": 59.0,
                            "refPer": 59.0,
                            "discountPct": 49.2,
                            "verified": True,
                        },
                    ]
                },
                "lastVerifiedQuotes": [
                    {
                        "runDate": "2026-12-19",
                        "sku_id": sku_id,
                        "platform": "coupang",
                        "status": "ok",
                        "fetched_at": "2026-12-19T23:04:00+08:00",
                        "url": "https://example.test/coupang",
                        "total_price": 120,
                        "packs": 4,
                        "in_stock": True,
                        "verified": True,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "prices.db"
    assert not db_path.exists()

    report = run_pipeline(
        db_path=db_path,
        output_html=tmp_path / "index.html",
        output_json=tmp_path / "data.json",
        report_path=tmp_path / "report.json",
        history_path=history_path,
        docs_json_path=tmp_path / "missing-docs.json",
        golden_path=tmp_path / "missing-golden.json",
        manual_quotes_path=tmp_path / "missing-manual.json",
        offline=True,
    )

    assert report["history_source"] == "price_history.json"
    assert report["bootstrapped_history_points"] >= 2

    store = PriceStorage(db_path)
    history = store.get_history(sku_id, limit=30)
    dates = [pt["runDate"] for pt in history]
    assert "2026-12-18" in dates
    assert "2026-12-19" in dates
    prior = next(pt for pt in history if pt["runDate"] == "2026-12-18")
    assert prior["coupangPer"] == 24.0
    assert prior["verified"] is True

    restored_quotes = store.get_quotes_for_date("2026-12-19")
    assert restored_quotes[sku_id]["coupang"].verified is True
    assert restored_quotes[sku_id]["coupang"].total_price == 120

    written = json.loads(history_path.read_text(encoding="utf-8"))
    written_dates = [pt["runDate"] for pt in written["historyBySku"][sku_id]]
    assert "2026-12-18" in written_dates
    assert "2026-12-19" in written_dates


def test_fresh_checkout_can_rebuild_history_from_docs_data_json(tmp_path: Path) -> None:
    sku_id = load_watchlist()[0].sku_id
    docs_json = tmp_path / "docs-data.json"
    docs_json.write_text(
        json.dumps(
            {
                "summary": {"run_date": "2026-12-19", "run_timestamp": "2026-12-19 23:04"},
                "items": [
                    {
                        "skuId": sku_id,
                        "title": "fixture",
                        "coupangLive": True,
                        "coupangSourceKind": "live",
                        "coupangRefDate": "2026-12-19",
                        "coupangTotal": 120,
                        "coupangPacks": 4,
                        "coupangUrl": "https://example.test/coupang",
                        "history": [
                            {
                                "runDate": "2026-12-17",
                                "coupangPer": 16.0,
                                "momoPer": 31.0,
                                "pchomePer": 59.0,
                                "refPer": 31.0,
                                "discountPct": 48.4,
                                "verified": False,
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "prices.db"
    history_path = tmp_path / "price_history.json"
    assert not db_path.exists()
    assert not history_path.exists()

    report = run_pipeline(
        db_path=db_path,
        output_html=tmp_path / "index.html",
        output_json=tmp_path / "out.json",
        report_path=tmp_path / "report.json",
        history_path=history_path,
        docs_json_path=docs_json,
        golden_path=tmp_path / "missing-golden.json",
        manual_quotes_path=None,
        offline=True,
    )

    assert report["history_source"] == "docs/data.json"
    store = PriceStorage(db_path)
    history = store.get_history(sku_id, limit=30)
    assert any(pt["runDate"] == "2026-12-17" and pt["coupangPer"] == 16.0 for pt in history)
    assert history_path.is_file()
