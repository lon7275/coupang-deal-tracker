"""Market-gap leaderboard evaluator and HTML renderer.

Replaces strict multi-gate hiding with a transparent, gap-ranked leaderboard of
all configured popular products, clearly tagging live-fetched market prices vs
reference estimates.
"""

from __future__ import annotations

import html
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from src.models import PlatformQuote, WatchItem
from src.rules import TAB_DEFS, claw_score, is_apple, is_snack

DEFAULT_LEADERBOARD_TEMPLATE = (
    Path(__file__).resolve().parent.parent / "templates" / "leaderboard.html"
)

PLATFORM_LABELS = {
    "coupang": "酷澎",
    "pchome": "PChome 24h",
    "momo": "momo",
    "apple": "Apple 官網",
}


@dataclass(slots=True)
class LeaderboardSummary:
    run_date: str
    run_timestamp: str
    total_items: int
    hot_gap_count: int  # gap >= 20%
    good_gap_count: int  # 10% <= gap < 20%
    reverse_count: int  # market cheaper than Coupang
    live_market_count: int  # items with at least 1 live-fetched market price today
    live_coupang_count: int
    blocked_count: int
    max_gap_pct: float | None
    top_item_label: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _unit(
    quote: PlatformQuote | None,
    fallback_total: float | None,
    fallback_packs: int | None,
    *,
    allow_oos: bool = False,
) -> tuple[float | None, float | None, int, bool, bool]:
    """Return (unit_price, total_price, packs, is_live_verified, is_oos)."""
    is_oos = quote is not None and (quote.in_stock is False or quote.status == "oos")
    if quote is not None and quote.total_price is not None and (allow_oos or not is_oos):
        packs = quote.packs if quote.packs and quote.packs > 0 else (fallback_packs or 1)
        return round(quote.total_price / packs, 2), float(quote.total_price), packs, bool(quote.verified), is_oos
    if fallback_total is not None:
        packs = fallback_packs if fallback_packs and fallback_packs > 0 else 1
        return round(fallback_total / packs, 2), float(fallback_total), packs, False, is_oos
    return None, None, fallback_packs or 1, False, is_oos


def _last_verified_coupang(
    history: list[dict[str, Any]],
    fallback_packs: int,
) -> tuple[float, float, int, str] | None:
    """Return (unit_price, total_price, packs, run_date) from most recent verified history point."""
    for pt in reversed(history):
        if pt.get("verified") and pt.get("coupangPer") is not None:
            per = float(pt["coupangPer"])
            packs = fallback_packs if fallback_packs > 0 else 1
            return per, round(per * packs, 2), packs, str(pt.get("runDate") or "")
    return None


def evaluate_leaderboard(
    items: list[WatchItem],
    quotes_by_sku: dict[str, dict[str, PlatformQuote]],
    history_by_sku: dict[str, list[dict[str, Any]]],
    run_date: str,
    run_timestamp: str,
) -> dict[str, Any]:
    """Rank all watched items by price gap against current market benchmarks."""
    rows: list[dict[str, Any]] = []
    live_market_count = 0
    live_coupang_count = 0
    blocked_count = 0

    for item in items:
        qd = quotes_by_sku.get(item.sku_id, {})
        hist = list(history_by_sku.get(item.sku_id, []))[-30:]
        cq = qd.get("coupang")
        pq = qd.get("pchome")
        mq = qd.get("momo")
        aq = qd.get("apple")

        blocked_count += sum(1 for q in qd.values() if q.status == "blocked")

        # Coupang price priority:
        # 1. Today's live verified quote
        # 2. Most recent verified historical quote (prevents unverified aggregator outliers)
        # 3. Seed estimate (explicitly flagged unverified)
        c_oos = cq is not None and (cq.in_stock is False or cq.status == "oos")
        c_packs = item.coupang_packs or 1
        c_source_kind = "unverified"
        c_ref_date: str | None = None

        if cq is not None and cq.verified and cq.total_price is not None and not c_oos:
            c_packs = cq.packs if cq.packs and cq.packs > 0 else c_packs
            c_total: float | None = float(cq.total_price)
            c_per: float | None = round(c_total / c_packs, 2)
            c_live = True
            c_source_kind = "live"
            c_ref_date = run_date
        else:
            hist_ver = _last_verified_coupang(hist, c_packs)
            if hist_ver is not None:
                c_per, c_total, c_packs, c_ref_date = hist_ver
                c_live = False
                c_source_kind = "history_verified"
            else:
                c_per, c_total, c_packs, c_live, _ = _unit(
                    cq, item.seed_coupang_total, item.coupang_packs, allow_oos=False
                )
                c_source_kind = "unverified"
        # PChome product API often reports Qty 0 even when a locked SKU still
        # has a usable regular price. Keep that verified price as today's live
        # market quote instead of falling back to the seed.
        p_keep_price = (
            pq is not None and pq.verified and pq.total_price is not None
        )
        p_per, p_total, p_packs, p_live, p_oos = _unit(
            pq, item.seed_pchome_total, item.pchome_packs, allow_oos=p_keep_price
        )
        if p_keep_price:
            p_oos = False
        m_per, m_total, m_packs, m_live, m_oos = _unit(
            mq, item.seed_momo_total, item.momo_packs, allow_oos=False
        )
        a_per, a_total, _, a_live, _ = _unit(
            aq, item.apple_official_total, 1, allow_oos=False
        )

        # Build market benchmark options: prefer live verified in-stock market prices
        live_options: list[tuple[str, float, str | None, str | None]] = []
        est_options: list[tuple[str, float, str | None, str | None]] = []

        if p_per is not None:
            p_url = (pq.url if pq and pq.url else item.pchome_url)
            p_title = pq.raw_title if pq and pq.raw_title else None
            (live_options if p_live else est_options).append(("pchome", p_per, p_url, p_title))
        if m_per is not None:
            m_url = (mq.url if mq and mq.url else item.momo_url)
            m_title = mq.raw_title if mq and mq.raw_title else None
            (live_options if m_live else est_options).append(("momo", m_per, m_url, m_title))
        if a_per is not None and is_apple(item.category):
            a_url = (aq.url if aq and aq.url else item.apple_official_url)
            (live_options if a_live else est_options).append(("apple", a_per, a_url, "Apple 台灣官網"))

        if live_options:
            live_market_count += 1
            # For Apple products, compare against lowest live retail/official market price
            # so reported savings are realistic and verifiable.
            live_options.sort(key=lambda x: x[1])
            market_source, market_per, market_url, market_title = live_options[0]
            market_live = True
        elif est_options:
            est_options.sort(key=lambda x: x[1])
            market_source, market_per, market_url, market_title = est_options[0]
            market_live = False
        else:
            market_source, market_per, market_url, market_title = None, None, None, None
            market_live = False

        if c_live:
            live_coupang_count += 1

        # Compute gap % & NT$ savings
        gap_pct: float | None = None
        save_per: float | None = None
        save_total: float | None = None
        if c_per is not None and market_per is not None and market_per > 0:
            gap_pct = round((market_per - c_per) / market_per * 100.0, 1)
            save_per = round(market_per - c_per, 2)
            save_total = round((market_per - c_per) * c_packs, 0)

        # Apple official gap separately (useful highlight even when PChome also discounts)
        apple_gap_pct: float | None = None
        if a_per is not None and c_per is not None and a_per > 0:
            apple_gap_pct = round((a_per - c_per) / a_per * 100.0, 1)

        if gap_pct is None:
            tier = "info"
        elif gap_pct >= 20.0:
            tier = "hot"
        elif gap_pct >= 10.0:
            tier = "good"
        elif gap_pct >= 0.0:
            tier = "close"
        else:
            tier = "reverse"

        snack = is_snack(item.category)
        g_per_ntd = (
            round(item.grams / c_per, 2)
            if (snack and item.grams and c_per and c_per > 0)
            else None
        )
        c_score = claw_score(item, coupang_per=c_per) if snack else None

        rows.append(
            {
                "skuId": item.sku_id,
                "title": item.title,
                "brand": item.brand,
                "flavor": item.flavor,
                "category": item.category,
                "isSnack": snack,
                "grams": item.grams,
                "gPerNtd": g_per_ntd,
                "clawScore": c_score,
                "tier": tier,
                "gapPct": gap_pct,
                "savePer": save_per,
                "saveTotal": save_total,
                "coupangPer": c_per,
                "coupangTotal": c_total,
                "coupangPacks": c_packs,
                "coupangUrl": (cq.url if cq and cq.url else item.coupang_url),
                "coupangLive": c_live,
                "coupangSourceKind": c_source_kind,  # live | history_verified | unverified
                "coupangRefDate": c_ref_date,
                "coupangBlocked": bool(cq and cq.status == "blocked"),
                "coupangOos": c_oos,
                "marketSource": market_source,
                "marketSourceLabel": PLATFORM_LABELS.get(market_source, "市價") if market_source else None,
                "marketPer": market_per,
                "marketUrl": market_url,
                "marketTitle": market_title,
                "marketLive": market_live,
                "pchomePer": p_per,
                "pchomeTotal": p_total,
                "pchomePacks": p_packs,
                "pchomeUrl": (pq.url if pq and pq.url else item.pchome_url),
                "pchomeLive": p_live,
                "pchomeOos": p_oos,
                "momoPer": m_per,
                "momoTotal": m_total,
                "momoPacks": m_packs,
                "momoUrl": (mq.url if mq and mq.url else item.momo_url),
                "momoLive": m_live,
                "applePer": a_per,
                "appleUrl": (aq.url if aq and aq.url else item.apple_official_url),
                "appleLive": a_live,
                "appleGapPct": apple_gap_pct,
                "history": list(history_by_sku.get(item.sku_id, []))[-30:],
            }
        )

    # Default sort: items with Coupang price first (verified basis before unverified estimates),
    # then newly added market-watch items sorted by live market price availability.
    rows.sort(
        key=lambda r: (
            r["coupangPer"] is not None,
            r["coupangSourceKind"] != "unverified",
            r["gapPct"] is not None,
            r["gapPct"] if r["gapPct"] is not None else -9999.0,
            r["saveTotal"] if r["saveTotal"] is not None else -9999.0,
        ),
        reverse=True,
    )

    tabs = [
        {
            "key": key,
            "cats": cats,
            "count": len(rows) if cats is None else sum(1 for r in rows if r["category"] in cats),
        }
        for key, cats in TAB_DEFS
    ]

    hot_count = sum(1 for r in rows if r["tier"] == "hot")
    good_count = sum(1 for r in rows if r["tier"] == "good")
    reverse_count = sum(1 for r in rows if r["tier"] == "reverse")
    top_row = rows[0] if rows and rows[0]["gapPct"] is not None else None

    summary = LeaderboardSummary(
        run_date=run_date,
        run_timestamp=run_timestamp,
        total_items=len(rows),
        hot_gap_count=hot_count,
        good_gap_count=good_count,
        reverse_count=reverse_count,
        live_market_count=live_market_count,
        live_coupang_count=live_coupang_count,
        blocked_count=blocked_count,
        max_gap_pct=top_row["gapPct"] if top_row else None,
        top_item_label=f"{top_row['brand']} {top_row['flavor']}" if top_row else None,
    )

    return {
        "mode": "leaderboard",
        "summary": summary.to_dict(),
        "tabs": tabs,
        "items": rows,
    }


def _safe_script_json(obj: object) -> str:
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_leaderboard_html(
    board: dict[str, Any],
    output_path: str | Path,
    template_path: str | Path | None = None,
) -> Path:
    """Render leaderboard dict into a clean, interactive static HTML page."""
    tpl_path = Path(template_path) if template_path else DEFAULT_LEADERBOARD_TEMPLATE
    template = tpl_path.read_text(encoding="utf-8")

    s = board["summary"]
    title = f"熱門商品市價價差排行｜{s['run_timestamp']} 更新"
    top_str = (
        f"，最大價差 {s['max_gap_pct']}%（{s['top_item_label']}）"
        if s.get("max_gap_pct") is not None
        else ""
    )
    meta_desc = (
        f"酷澎 vs 市面即時價格（PChome 24h／Apple 官網／momo）熱門商品價差排行榜："
        f"共 {s['total_items']} 款、大價差（≥20%）{s['hot_gap_count']} 款{top_str}。"
    )
    cheaper_count = sum(
        1 for r in board.get("items") or [] if r.get("gapPct") is not None and r["gapPct"] > 0
    )
    snapshot_line = (
        f"每日自動更新 · {s['run_timestamp']}（Asia/Taipei）· "
        f"追蹤 {s['total_items']} 款熱門商品 · 列出 {cheaper_count} 款酷澎比較便宜"
    )

    counts_html = "\n      ".join(
        [
            f'<span class="hot">大價差 ≥20%：{s["hot_gap_count"]} 款</span>',
            f'<span>有價差 10–19%：{s["good_gap_count"]} 款</span>',
            f'<span>列出酷澎比較便宜：{cheaper_count} 款</span>',
            f'<span>市價即時抓取：{s["live_market_count"]}/{s["total_items"]} 款</span>',
            f'<span>酷澎即時核實：{s["live_coupang_count"]}/{s["total_items"]} 款</span>',
        ]
    )

    replacements = {
        "{{TITLE}}": html.escape(title, quote=True),
        "{{META_DESCRIPTION}}": html.escape(meta_desc, quote=True),
        "{{SNAPSHOT_LINE}}": html.escape(snapshot_line),
        "{{COUNTS_HTML}}": counts_html,
        "{{BOARD_JSON}}": _safe_script_json(board),
    }

    rendered = template
    for marker, val in replacements.items():
        if marker not in rendered:
            raise ValueError(f"Leaderboard template missing placeholder: {marker}")
        rendered = rendered.replace(marker, val)

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8")
    return out_path
