"""SQLite persistence for daily quotes, 30-day price history, and run logs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from src.models import HistoryPoint, PlatformQuote, RunSummary

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    status TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    url TEXT,
    total_price REAL,
    packs INTEGER,
    in_stock INTEGER,
    verified INTEGER NOT NULL DEFAULT 0,
    rating REAL,
    review_count INTEGER,
    sales_rank INTEGER,
    expiry_date TEXT,
    wow_total REAL,
    seller_type TEXT,
    warranty_note TEXT,
    raw_title TEXT,
    error TEXT,
    UNIQUE(run_date, sku_id, platform)
);

CREATE TABLE IF NOT EXISTS daily_history (
    run_date TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    coupang_per REAL,
    momo_per REAL,
    pchome_per REAL,
    ref_per REAL,
    discount_pct REAL,
    verified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_date, sku_id)
);

CREATE TABLE IF NOT EXISTS run_logs (
    run_date TEXT PRIMARY KEY,
    run_timestamp TEXT NOT NULL,
    summary_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_history_sku_date
    ON daily_history (sku_id, run_date);
"""


class PriceStorage:
    """Local SQLite store acting as SSOT for historical prices and run logs."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def save_quote(self, run_date: str, quote: PlatformQuote) -> None:
        """Upsert a quote without overwriting an existing verified quote with a failed/blocked one."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT verified, status FROM quotes WHERE run_date = ? AND sku_id = ? AND platform = ?",
                (run_date, quote.sku_id, quote.platform),
            ).fetchone()
            if existing and existing["verified"] == 1 and not quote.verified:
                return

            conn.execute(
                """
                INSERT INTO quotes (
                    run_date, sku_id, platform, status, fetched_at, url,
                    total_price, packs, in_stock, verified, rating,
                    review_count, sales_rank, expiry_date, wow_total,
                    seller_type, warranty_note, raw_title, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_date, sku_id, platform) DO UPDATE SET
                    status=excluded.status,
                    fetched_at=excluded.fetched_at,
                    url=excluded.url,
                    total_price=excluded.total_price,
                    packs=excluded.packs,
                    in_stock=excluded.in_stock,
                    verified=excluded.verified,
                    rating=excluded.rating,
                    review_count=excluded.review_count,
                    sales_rank=excluded.sales_rank,
                    expiry_date=excluded.expiry_date,
                    wow_total=excluded.wow_total,
                    seller_type=excluded.seller_type,
                    warranty_note=excluded.warranty_note,
                    raw_title=excluded.raw_title,
                    error=excluded.error
                """,
                (
                    run_date,
                    quote.sku_id,
                    quote.platform,
                    quote.status,
                    quote.fetched_at,
                    quote.url,
                    quote.total_price,
                    quote.packs,
                    None if quote.in_stock is None else int(quote.in_stock),
                    int(quote.verified),
                    quote.rating,
                    quote.review_count,
                    quote.sales_rank,
                    quote.expiry_date,
                    quote.wow_total,
                    quote.seller_type,
                    quote.warranty_note,
                    quote.raw_title,
                    quote.error,
                ),
            )

    def get_quotes_for_date(self, run_date: str) -> dict[str, dict[str, PlatformQuote]]:
        """Return mapping sku_id -> platform -> PlatformQuote for run_date."""
        result: dict[str, dict[str, PlatformQuote]] = {}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM quotes WHERE run_date = ?", (run_date,)
            ).fetchall()
        for row in rows:
            q = PlatformQuote(
                sku_id=row["sku_id"],
                platform=row["platform"],
                status=row["status"],
                fetched_at=row["fetched_at"],
                url=row["url"],
                total_price=row["total_price"],
                packs=row["packs"],
                in_stock=None if row["in_stock"] is None else bool(row["in_stock"]),
                verified=bool(row["verified"]),
                rating=row["rating"],
                review_count=row["review_count"],
                sales_rank=row["sales_rank"],
                expiry_date=row["expiry_date"],
                wow_total=row["wow_total"],
                seller_type=row["seller_type"],
                warranty_note=row["warranty_note"],
                raw_title=row["raw_title"],
                error=row["error"],
            )
            result.setdefault(q.sku_id, {})[q.platform] = q
        return result

    def save_history_point(self, sku_id: str, point: HistoryPoint) -> None:
        """Upsert one day's price summary; never downgrade verified=True to verified=False."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT verified FROM daily_history WHERE run_date = ? AND sku_id = ?",
                (point.runDate, sku_id),
            ).fetchone()
            if existing and existing["verified"] == 1 and not point.verified:
                return

            conn.execute(
                """
                INSERT INTO daily_history (
                    run_date, sku_id, coupang_per, momo_per, pchome_per,
                    ref_per, discount_pct, verified
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_date, sku_id) DO UPDATE SET
                    coupang_per=excluded.coupang_per,
                    momo_per=excluded.momo_per,
                    pchome_per=excluded.pchome_per,
                    ref_per=excluded.ref_per,
                    discount_pct=excluded.discount_pct,
                    verified=excluded.verified
                """,
                (
                    point.runDate,
                    sku_id,
                    point.coupangPer,
                    point.momoPer,
                    point.pchomePer,
                    point.refPer,
                    point.discountPct,
                    int(point.verified),
                ),
            )

    def get_history(self, sku_id: str, limit: int = 30) -> list[dict[str, Any]]:
        """Return up to `limit` most recent history points ordered oldest -> newest."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT run_date, coupang_per, momo_per, pchome_per, ref_per, discount_pct, verified
                FROM daily_history
                WHERE sku_id = ?
                ORDER BY run_date DESC
                LIMIT ?
                """,
                (sku_id, limit),
            ).fetchall()
        points = [
            {
                "runDate": r["run_date"],
                "coupangPer": r["coupang_per"],
                "momoPer": r["momo_per"],
                "pchomePer": r["pchome_per"],
                "refPer": r["ref_per"],
                "discountPct": r["discount_pct"],
                "verified": bool(r["verified"]),
            }
            for r in reversed(rows)
        ]
        return points

    def save_run_summary(self, summary: RunSummary) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO run_logs (run_date, run_timestamp, summary_json)
                VALUES (?, ?, ?)
                ON CONFLICT(run_date) DO UPDATE SET
                    run_timestamp=excluded.run_timestamp,
                    summary_json=excluded.summary_json
                """,
                (summary.run_date, summary.run_timestamp, json.dumps(summary.to_dict(), ensure_ascii=False)),
            )

    def get_latest_run_summary(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT summary_json FROM run_logs ORDER BY run_date DESC LIMIT 1"
            ).fetchone()
        return json.loads(row["summary_json"]) if row else None

    def has_history(self) -> bool:
        """Return True when daily_history already contains at least one point."""
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM daily_history LIMIT 1").fetchone()
        return row is not None

    def export_history_by_sku(self, limit: int = 30) -> dict[str, list[dict[str, Any]]]:
        """Return up to `limit` most recent points per SKU, oldest -> newest."""
        with self._connect() as conn:
            sku_rows = conn.execute(
                "SELECT DISTINCT sku_id FROM daily_history ORDER BY sku_id"
            ).fetchall()
        return {row["sku_id"]: self.get_history(row["sku_id"], limit=limit) for row in sku_rows}

    def get_last_verified_quotes(self) -> list[dict[str, Any]]:
        """Return the newest verified quote for each SKU/platform pair."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT q.*
                FROM quotes q
                INNER JOIN (
                    SELECT sku_id, platform, MAX(run_date) AS run_date
                    FROM quotes
                    WHERE verified = 1
                    GROUP BY sku_id, platform
                ) latest
                    ON q.sku_id = latest.sku_id
                    AND q.platform = latest.platform
                    AND q.run_date = latest.run_date
                WHERE q.verified = 1
                ORDER BY q.sku_id, q.platform
                """
            ).fetchall()
        quotes: list[dict[str, Any]] = []
        for row in rows:
            quotes.append(
                {
                    "runDate": row["run_date"],
                    "sku_id": row["sku_id"],
                    "platform": row["platform"],
                    "status": row["status"],
                    "fetched_at": row["fetched_at"],
                    "url": row["url"],
                    "total_price": row["total_price"],
                    "packs": row["packs"],
                    "in_stock": None if row["in_stock"] is None else bool(row["in_stock"]),
                    "verified": True,
                    "rating": row["rating"],
                    "review_count": row["review_count"],
                    "sales_rank": row["sales_rank"],
                    "expiry_date": row["expiry_date"],
                    "wow_total": row["wow_total"],
                    "seller_type": row["seller_type"],
                    "warranty_note": row["warranty_note"],
                    "raw_title": row["raw_title"],
                    "error": row["error"],
                }
            )
        return quotes
