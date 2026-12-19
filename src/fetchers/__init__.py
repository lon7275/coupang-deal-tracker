"""Fetcher protocol and shared helpers for platform adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone

from src.models import PlatformName, PlatformQuote, WatchItem

TAIPEI_TZ = timezone(timedelta(hours=8))


def now_taipei_iso() -> str:
    return datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")


class PlatformFetcher(ABC):
    """Base interface that every platform adapter must implement."""

    platform: PlatformName

    @abstractmethod
    def fetch(self, item: WatchItem) -> PlatformQuote:
        """Fetch live price/stock/metadata for `item` on this platform.

        Must NEVER raise unhandled network/parse exceptions; return a
        PlatformQuote with status in {"ok", "oos", "blocked", "not_found", "error", "skipped"}.
        Must NEVER attempt to bypass CAPTCHA or anti-bot challenges.
        """
