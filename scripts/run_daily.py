"""Daily runner CLI: fetch live market quotes -> store history -> build deal leaderboard -> docs/index.html."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.fetchers import TAIPEI_TZ
from src.fetchers.manual_import import export_manual_template
from src.fetchers.orchestrator import fetch_all_quotes
from src.leaderboard import evaluate_leaderboard, render_leaderboard_html
from src.models import HistoryPoint, PlatformQuote, RunSummary
from src.render import render_html
from src.rules import evaluate_daily, select_verification_targets
from src.storage import PriceStorage
from src.watchlist import load_watchlist, load_watchlist_config


def bootstrap_history_from_golden(storage: PriceStorage, golden_path: Path) -> int:
    """Seed SQLite daily_history from golden_snapshot.json if DB has no history yet."""
    if not golden_path.is_file():
        return 0
    items = load_watchlist()
    if any(storage.get_history(it.sku_id, limit=1) for it in items):
        return 0

    raw = json.loads(golden_path.read_text(encoding="utf-8")).get("data", {})
    golden_flat = (
        raw.get("deals", [])
        + raw.get("reverse", [])
        + raw.get("claw", [])
        + raw.get("candidates", [])
    )
    inserted = 0
    for item, g in zip(items, golden_flat):
        for pt in g.get("history", []):
            storage.save_history_point(
                item.sku_id,
                HistoryPoint(
                    runDate=pt["runDate"],
                    coupangPer=pt.get("coupangPer"),
                    momoPer=pt.get("momoPer"),
                    pchomePer=pt.get("pchomePer"),
                    refPer=pt.get("refPer"),
                    discountPct=pt.get("discountPct"),
                    verified=bool(pt.get("verified", False)),
                ),
            )
            inserted += 1
    return inserted


def run_pipeline(
    *,
    db_path: Path = ROOT / "data" / "prices.db",
    output_html: Path = ROOT / "docs" / "index.html",
    output_json: Path = ROOT / "docs" / "data.json",
    report_path: Path = ROOT / "data" / "last_run_report.json",
    manual_quotes_path: Path | None = ROOT / "data" / "manual_quotes.json",
    export_template_path: Path | None = None,
    mode: str = "leaderboard",
    fetch_all: bool = True,
    offline: bool = False,
    strict: bool = False,
    force: bool = False,
    delay_seconds: float = 0.15,
    timeout: float = 12.0,
) -> dict:
    now = datetime.now(TAIPEI_TZ)
    run_date = now.strftime("%Y-%m-%d")
    run_timestamp = now.strftime("%Y-%m-%d %H:%M")

    cfg = load_watchlist_config()
    items = load_watchlist()
    storage = PriceStorage(db_path)
    bootstrapped = bootstrap_history_from_golden(storage, ROOT / "data" / "golden_snapshot.json")

    if export_template_path is not None:
        export_manual_template(items, export_template_path)

    existing_today = storage.get_quotes_for_date(run_date)
    manual_path = manual_quotes_path if (manual_quotes_path and manual_quotes_path.is_file()) else None

    if offline:
        if manual_path is not None:
            from src.fetchers.manual_import import load_manual_quotes
            for mq in load_manual_quotes(manual_path):
                storage.save_quote(run_date, mq)
        quotes_by_sku: dict[str, dict[str, PlatformQuote]] = storage.get_quotes_for_date(run_date)
    else:
        target_ids = None if fetch_all else select_verification_targets(items, existing_today)
        fetched = fetch_all_quotes(
            items,
            target_sku_ids=target_ids,
            manual_quotes_path=manual_path,
            delay_seconds=delay_seconds,
            timeout=timeout,
            enable_pchome_search_fallback=True,
        )
        for sku_id, plat_map in fetched.items():
            for quote in plat_map.values():
                storage.save_quote(run_date, quote)
        quotes_by_sku = storage.get_quotes_for_date(run_date)

    history_by_sku = {it.sku_id: storage.get_history(it.sku_id, limit=30) for it in items}

    if mode == "strict":
        payload = evaluate_daily(
            items,
            quotes_by_sku,
            history_by_sku,
            run_date=run_date,
            run_timestamp=run_timestamp,
            rules_cfg=cfg.get("rules"),
        )
        for rec in payload.deals + payload.reverse + payload.claw + payload.candidates:
            sku_id = rec.get("skuId")
            if not sku_id:
                continue
            storage.save_history_point(
                sku_id,
                HistoryPoint(
                    runDate=run_date,
                    coupangPer=rec.get("coupangPer"),
                    momoPer=rec.get("momoPer"),
                    pchomePer=rec.get("pchomePer"),
                    refPer=rec.get("refPer"),
                    discountPct=rec.get("discountPct"),
                    verified=bool(rec.get("coupangVerified")),
                ),
            )
        history_by_sku = {it.sku_id: storage.get_history(it.sku_id, limit=30) for it in items}
        payload = evaluate_daily(
            items,
            quotes_by_sku,
            history_by_sku,
            run_date=run_date,
            run_timestamp=run_timestamp,
            rules_cfg=cfg.get("rules"),
        )
        storage.save_run_summary(payload.summary)

        skipped_overwrite = False
        if strict and not force and not offline and payload.summary.verified_quotes_count == 0 and output_html.is_file():
            skipped_overwrite = True
        else:
            render_html(payload, output_html)
            output_json.parent.mkdir(parents=True, exist_ok=True)
            output_json.write_text(
                json.dumps(
                    {
                        "summary": payload.summary.to_dict(),
                        "tabs": payload.tabs,
                        "data": payload.to_frontend_data(),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            (output_html.parent / ".nojekyll").write_text("", encoding="utf-8")

        summary_dict = payload.summary.to_dict()
    else:
        board = evaluate_leaderboard(
            items,
            quotes_by_sku,
            history_by_sku,
            run_date=run_date,
            run_timestamp=run_timestamp,
        )
        for row in board["items"]:
            storage.save_history_point(
                row["skuId"],
                HistoryPoint(
                    runDate=run_date,
                    coupangPer=row.get("coupangPer"),
                    momoPer=row.get("momoPer"),
                    pchomePer=row.get("pchomePer"),
                    refPer=row.get("marketPer"),
                    discountPct=row.get("gapPct"),
                    verified=bool(row.get("coupangLive")),
                ),
            )
        history_by_sku = {it.sku_id: storage.get_history(it.sku_id, limit=30) for it in items}
        board = evaluate_leaderboard(
            items,
            quotes_by_sku,
            history_by_sku,
            run_date=run_date,
            run_timestamp=run_timestamp,
        )
        bs = board["summary"]
        storage.save_run_summary(
            RunSummary(
                run_date=run_date,
                run_timestamp=run_timestamp,
                total_scanned=bs["total_items"],
                total_tracked=bs["total_items"],
                deals_count=bs["hot_gap_count"] + bs["good_gap_count"],
                reverse_count=bs["reverse_count"],
                verified_quotes_count=bs["live_market_count"] + bs["live_coupang_count"],
                blocked_quotes_count=bs["blocked_count"],
            )
        )

        skipped_overwrite = False
        if strict and not force and not offline and bs["live_market_count"] == 0 and output_html.is_file():
            skipped_overwrite = True
        else:
            render_leaderboard_html(board, output_html)
            output_json.parent.mkdir(parents=True, exist_ok=True)
            output_json.write_text(
                json.dumps(board, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (output_html.parent / ".nojekyll").write_text("", encoding="utf-8")

        summary_dict = bs

    report = {
        "mode": mode,
        "run_date": run_date,
        "run_timestamp": run_timestamp,
        "bootstrapped_history_points": bootstrapped,
        "skipped_overwrite": skipped_overwrite,
        "output_html": str(output_html),
        "summary": summary_dict,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def publish_docs_to_git(run_timestamp: str) -> bool:
    """Stage docs/ and push to origin main if there are changes."""
    subprocess.run(["git", "add", "docs/index.html", "docs/data.json", "docs/.nojekyll"], cwd=ROOT, check=True)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
    if diff.returncode == 0:
        return False
    subprocess.run(
        ["git", "commit", "-m", f"chore(data): daily snapshot {run_timestamp}"],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(["git", "push", "origin", "main"], cwd=ROOT, check=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Coupang daily deal tracker pipeline")
    parser.add_argument("--mode", choices=["leaderboard", "strict"], default="leaderboard")
    parser.add_argument("--tiered-only", action="store_true", help="Only fetch top-N tiered SKUs instead of all")
    parser.add_argument("--offline", action="store_true", help="Render from local DB/seed without HTTP fetches")
    parser.add_argument("--strict", action="store_true", help="Do not overwrite docs/index.html if 0 live market quotes")
    parser.add_argument("--force", action="store_true", help="Force overwrite even under --strict")
    parser.add_argument("--manual-quotes", type=Path, default=ROOT / "data" / "manual_quotes.json")
    parser.add_argument("--export-manual-template", type=Path, default=None)
    parser.add_argument("--publish", action="store_true", help="Commit and push docs/ to origin main")
    args = parser.parse_args()

    report = run_pipeline(
        manual_quotes_path=args.manual_quotes,
        export_template_path=args.export_manual_template,
        mode=args.mode,
        fetch_all=not args.tiered_only,
        offline=args.offline,
        strict=args.strict,
        force=args.force,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))

    if args.publish and not report["skipped_overwrite"]:
        pushed = publish_docs_to_git(report["run_timestamp"])
        print(f"Published to git: {pushed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
