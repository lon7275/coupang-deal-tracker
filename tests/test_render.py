"""Tests for static HTML rendering, dynamic header injection, and XSS safety."""

from __future__ import annotations

from pathlib import Path

from src.models import DailyPayload, RunSummary
from src.render import render_html


def test_render_html_injects_dynamic_summary_and_escapes_script(tmp_path: Path) -> None:
    summary = RunSummary(
        run_date="2027-01-15",
        run_timestamp="2027-01-15 09:45",
        total_scanned=42,
        total_tracked=42,
        deals_count=1,
        reverse_count=0,
        candidates_count=2,
        claw_count=1,
        excluded_oos_count=3,
        excluded_expiry_count=1,
        excluded_over_25_count=2,
        today_notes=["雙邊核實特價 1 款：測試商品 <script>alert(1)</script>"],
    )
    payload = DailyPayload(
        summary=summary,
        tabs=[{"key": "全部", "cats": None, "count": 42}],
        deals=[
            {
                "brand": "Apple",
                "flavor": "Test </script><script>boom()</script>",
                "category": "Apple 生態",
                "appleDealEligible": True,
                "appleOfficialPct": 20.5,
            }
        ],
        reverse=[],
        claw=[],
        candidates=[],
    )

    out_file = tmp_path / "index.html"
    render_html(payload, out_file)
    rendered = out_file.read_text(encoding="utf-8")

    # Dynamic timestamp and counts present; old snapshot timestamp NOT leaked
    assert "2027-01-15 09:45" in rendered
    assert "2026-12-19 10:18" not in rendered
    assert "真特價 1 款" in rendered
    assert "追蹤中 42 款" in rendered
    assert "已排除缺貨 3 款" in rendered
    assert "低於 Apple 官網最高 20.5%" in rendered
    assert "今日 1 款 · 依 g/NT$ 排序" in rendered

    # Script breakout escaped and HTML escaped
    assert "</script><script>boom()" not in rendered
    assert "<\\/script><script>boom()" in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered

    # No unresolved placeholders or mojibake
    assert "{{" not in rendered
    assert 'var currentTab = "全部";' in rendered
