"""Shared data contracts for Coupang daily deal tracker.

Both `feat/fetchers` and `feat/rules-render` MUST conform to these dataclasses
and field names so the pipeline integrates cleanly on `main`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

PlatformName = Literal["coupang", "momo", "pchome", "apple"]
FetchStatus = Literal["ok", "oos", "blocked", "not_found", "error", "skipped"]


@dataclass(slots=True)
class WatchItem:
    """Static definition of one tracked SKU from config/watchlist.json."""

    sku_id: str
    title: str
    brand: str
    flavor: str
    category: str  # 餅乾 | 洋芋片 | 電腦周邊 | 充電配件 | 筆電 | iPhone | iPad | Mac | Apple 生態
    threshold_pct: float
    coupang_url: str | None = None
    coupang_packs: int = 1
    momo_url: str | None = None
    momo_packs: int | None = None
    momo_match: str | None = None
    pchome_url: str | None = None
    pchome_packs: int | None = None
    pchome_match: str | None = None
    apple_official_url: str | None = None
    apple_official_total: float | None = None
    grams: float | None = None
    package_dimensions: str | None = None
    spec_confirmed: bool = False
    spec_note: str | None = None
    source_aligned: bool = False
    source_note: str | None = None
    seed_coupang_total: float | None = None
    seed_momo_total: float | None = None
    seed_pchome_total: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> WatchItem:
        return cls(**raw)


@dataclass(slots=True)
class PlatformQuote:
    """Result of fetching a single platform page/API for one SKU."""

    sku_id: str
    platform: PlatformName
    status: FetchStatus
    fetched_at: str  # ISO-8601 timestamp in Asia/Taipei, e.g. 2026-12-19T10:18:00+08:00
    url: str | None = None
    total_price: float | None = None
    packs: int | None = None
    in_stock: bool | None = None
    verified: bool = False  # True ONLY when live product page/API confirmed regular price
    rating: float | None = None
    review_count: int | None = None
    sales_rank: int | None = None
    expiry_date: str | None = None  # YYYY-MM-DD if stated on page
    wow_total: float | None = None
    seller_type: str | None = None  # e.g. "自營" | "第三方"
    warranty_note: str | None = None
    raw_title: str | None = None
    error: str | None = None

    @property
    def unit_price(self) -> float | None:
        if self.total_price is None:
            return None
        p = self.packs if self.packs and self.packs > 0 else 1
        return round(self.total_price / p, 2)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PlatformQuote:
        return cls(**raw)


@dataclass(slots=True)
class HistoryPoint:
    """One daily price point for the 30-day sparkline."""

    runDate: str  # YYYY-MM-DD
    coupangPer: float | None
    momoPer: float | None
    pchomePer: float | None
    refPer: float | None
    discountPct: float | None
    verified: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class RunSummary:
    """High-level metrics for header counters, today section, and health checks."""

    run_date: str  # YYYY-MM-DD
    run_timestamp: str  # YYYY-MM-DD HH:MM (Asia/Taipei)
    total_scanned: int = 0
    total_tracked: int = 0
    deals_count: int = 0
    reverse_count: int = 0
    candidates_count: int = 0
    claw_count: int = 0
    excluded_oos_count: int = 0
    excluded_expiry_count: int = 0
    excluded_over_25_count: int = 0
    verified_quotes_count: int = 0
    blocked_quotes_count: int = 0
    error_quotes_count: int = 0
    today_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DailyPayload:
    """Final JSON structure injected into the public static HTML template.

    Keys in `data` (`deals`, `reverse`, `claw`, `candidates`) match the exact
    camelCase schema expected by the existing frontend JS in
    `ku-peng-te-jia-zhui-zong-gong-kai-ban.html`.
    """

    summary: RunSummary
    tabs: list[dict[str, Any]]
    deals: list[dict[str, Any]]
    reverse: list[dict[str, Any]]
    claw: list[dict[str, Any]]
    candidates: list[dict[str, Any]]

    def to_frontend_data(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "candidates": self.candidates,
            "claw": self.claw,
            "deals": self.deals,
            "reverse": self.reverse,
        }
