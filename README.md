# 酷澎每日特價追蹤系統（Coupang Daily Deal Tracker）

本機 Windows 每日排程抓取並比對酷澎（Coupang TW）vs momo／PChome 24h（＋Apple 官網）同規格一般售價，輸出雙邊核實真特價、反向特價與娃娃機零食排行，並自動發布公開靜態網頁至 GitHub Pages。

## 目錄結構
- `config/watchlist.json`：追蹤商品種子主檔與類別門檻
- `src/models.py`：共用資料契約（`WatchItem`、`PlatformQuote`、`HistoryPoint`、`RunSummary`、`DailyPayload`）
- `src/storage.py`：本機 SQLite 歷史庫（防降級覆蓋保護）
- `data/price_history.json`：可提交的 30 日價格歷史與最近核實報價；雲端 runner 在沒有 `prices.db` 時由此還原
- `src/fetchers/`：各平台抓價模組與人工核實匯入
- `src/rules.py`：比價規則引擎、娃娃機適合度與排除判定
- `src/render.py`＋`templates/index.html`：靜態公開網頁建置
- `docs/`：GitHub Pages 發布輸出目錄
- `data/golden_snapshot.json`：2026-12-19 黃金樣本（供回歸測試）

## 測試
```powershell
pytest
```
