# 酷澎每日特價追蹤系統（Coupang Daily Deal Tracker）

每日抓取並比對酷澎（Coupang TW）vs momo／PChome 24h（＋Apple 官網）同規格一般售價，輸出市價差距排行，並自動發布公開靜態網頁至 GitHub Pages。

公開頁：https://lon7275.github.io/coupang-deal-tracker/

電腦可以關機。雲端排程在 GitHub Actions 執行，不必依賴本機 Windows 開機。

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
- `.github/workflows/daily-deal-tracker.yml`：雲端每日排程
- `scripts/install_task.ps1`：本機 Windows 工作排程器安裝腳本（可與雲端並存）

## 雲端排程（GitHub Actions）
工作流程 `.github/workflows/daily-deal-tracker.yml` 每天 **09:45 Asia/Taipei** 執行，也可在 Actions 頁用 `workflow_dispatch` 手動觸發。

排程工作流程必須存在於預設分支 `main` 才會依 cron 執行。流程會：

1. 簽出 `main`
2. 安裝 Python 相依套件
3. 執行 `python scripts/run_daily.py --strict`
4. 若 `docs/` 或 `data/price_history.json` 有變更，以預設 `GITHUB_TOKEN` 提交並推送到 `main`

GitHub Pages 來源是 `main` 的 `/docs`。Action 把更新後的 `docs/` 推上 `main` 之後，公開頁會跟著更新。

酷澎與 momo 常封鎖自動抓取。只要當日仍有即時市價（例如 PChome），`--strict` 仍會發布市價排行；只有完全沒有即時市價時才保留既有 `docs/index.html`。

### 必要權限
此 workflow 宣告：

```yaml
permissions:
  contents: write
```

儲存庫還需要允許 Actions 寫入：

1. 打開 **Settings → Actions → General**
2. 在 **Workflow permissions** 選擇 **Read and write permissions**
3. 儲存

不需要把個人權杖或其它密鑰寫進 repo。推送使用 GitHub 自動提供的 `GITHUB_TOKEN`。

## 本機 Windows 排程
既有本機排程可繼續使用，與雲端排程並存。預設每天 09:45 執行 `scripts/run_daily.py --strict`：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
```

若要本機跑完後自行 commit/push，加上 `-Publish`。雲端排程已能在關機時更新 Pages，本機排程改為備援即可。

## 測試
```powershell
pytest
```
