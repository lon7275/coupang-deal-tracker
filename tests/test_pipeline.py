"""End-to-end offline pipeline tests including strict anti-blank guardrail."""

from __future__ import annotations

from pathlib import Path

from scripts.run_daily import run_pipeline


def test_run_pipeline_offline_generates_valid_static_site(tmp_path: Path) -> None:
    db_path = tmp_path / "prices.db"
    out_html = tmp_path / "docs" / "index.html"
    out_json = tmp_path / "docs" / "data.json"
    report_path = tmp_path / "last_run_report.json"
    tpl_export = tmp_path / "manual_template.json"

    report = run_pipeline(
        db_path=db_path,
        output_html=out_html,
        output_json=out_json,
        report_path=report_path,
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
