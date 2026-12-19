"""Render DailyPayload into the public static HTML snapshot."""

from __future__ import annotations

import html
import json
from pathlib import Path

from src.models import DailyPayload

DEFAULT_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "templates" / "index.html"


def _safe_script_json(obj: object) -> str:
    """Serialize JSON safely for inline <script> context (prevents </script> breakouts)."""
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _build_counts_html(payload: DailyPayload) -> str:
    s = payload.summary
    chips = [
        f'<span class="hot">真特價 {s.deals_count} 款</span>',
        f"<span>反向特價 {s.reverse_count} 款</span>",
        f"<span>待核實候選 {s.candidates_count} 款</span>",
        f"<span>追蹤中 {s.total_tracked} 款</span>",
        f"<span>已排除缺貨 {s.excluded_oos_count} 款</span>",
        f"<span>已排除效期剩不到 3 個月 {s.excluded_expiry_count} 款</span>",
        f"<span>已排除每包超過 NT$25 {s.excluded_over_25_count} 款</span>",
    ]
    apple_pcts = [
        d["appleOfficialPct"]
        for d in payload.deals
        if d.get("appleDealEligible") and d.get("appleOfficialPct") is not None
    ]
    if apple_pcts:
        max_pct = max(apple_pcts)
        chips.append(f'<span class="hot">低於 Apple 官網最高 {max_pct:.1f}%</span>')
    return "\n      ".join(chips)


def _build_today_html(payload: DailyPayload) -> str:
    paragraphs = []
    for note in payload.summary.today_notes:
        if "：" in note:
            head, tail = note.split("：", 1)
            paragraphs.append(
                f'<p><b>{html.escape(head)}</b><span class="dim">：{html.escape(tail)}</span></p>'
            )
        else:
            paragraphs.append(f"<p>{html.escape(note)}</p>")
    return "\n    ".join(paragraphs)


def render_html(
    payload: DailyPayload,
    output_path: str | Path,
    template_path: str | Path | None = None,
) -> Path:
    """Inject DailyPayload into templates/index.html and write UTF-8 static HTML."""
    tpl_path = Path(template_path) if template_path else DEFAULT_TEMPLATE_PATH
    template = tpl_path.read_text(encoding="utf-8")

    s = payload.summary
    page_title = f"酷澎特價追蹤公開版｜{s.run_timestamp} 每日核實"
    meta_desc = (
        f"酷澎 vs momo / PChome 同規格比價公開靜態快照：{s.run_timestamp} 每日核實，"
        f"雙邊核實特價 {s.deals_count} 款、反向特價 {s.reverse_count} 款、"
        f"待核實 {s.candidates_count} 款。"
    )
    snapshot_line = (
        f"公開靜態快照 · {s.run_timestamp} 每日核實（Asia/Taipei）· "
        f"比對 {s.total_scanned} 筆追蹤商品 · 下單前以各平台商品頁為準"
    )
    claw_count_text = f"今日 {s.claw_count} 款 · 依 g/NT$ 排序"

    replacements = {
        "{{TITLE}}": html.escape(page_title, quote=True),
        "{{META_DESCRIPTION}}": html.escape(meta_desc, quote=True),
        "{{SNAPSHOT_LINE}}": html.escape(snapshot_line),
        "{{COUNTS_HTML}}": _build_counts_html(payload),
        "{{TODAY_HTML}}": _build_today_html(payload),
        "{{CLAW_COUNT_TEXT}}": html.escape(claw_count_text),
        "{{FOOTER_SNAPSHOT_LEAD}}": html.escape(
            f"這是 {s.run_timestamp} 每日核實的公開靜態快照。"
        ),
        "{{DATA_JSON}}": _safe_script_json(payload.to_frontend_data()),
        "{{TABS_JSON}}": _safe_script_json(payload.tabs),
    }

    rendered = template
    for marker, value in replacements.items():
        if marker not in rendered:
            raise ValueError(f"Template missing required placeholder: {marker}")
        rendered = rendered.replace(marker, value)

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8")
    return out_path
