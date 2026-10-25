# 會員 Google AI 試穿

更新：2026-10-22；已依使用者要求恢復工作。最新驗收與啟動狀態以本文件為準；先前暫停時的歷史快照留於 `try-on-handoff-2026-10-22.md`。

## 實作範圍

React `/try-on` → FastAPI 私有上傳／照片驗證 → PostgreSQL 任務 → 獨立 worker → Google `virtual-try-on-001` → 私有結果 → React 顯示及 `/account/generations` 管理。

- Firebase 登入且信箱驗證後，才能上傳、生成與管理本人照片；每位旅客／角色獨立 session，刷新可恢復。
- JPEG／PNG／HEIC，輸入最多10MB、至少256×256、最多2000萬像素；解碼、轉向、縮至2048、移除EXIF／GPS，私有檔權限600。
- 原圖至本人刪除／替換或帳號刪除為止。替換／刪除會取消未完成任務；已完成結果獨立保留。
- 每位會員每天網站5次，以日本午夜換日；確認提交才計次。相同冪等鍵不重複計次，同時僅一個待處理任務。已提交的失敗／取消仍保留使用紀錄。
- 成功完成起保存7天；讀取立即查核到期，worker清除實體檔。原圖、結果分開刪除；帳號刪除會清除試穿資料。
- 圖片使用短效簽章連結，原圖與結果URL五分鐘，前端開啟時每四分鐘／回到視窗刷新；上傳URL十分鐘且一次使用。私人回應no-store。
- Google連線中斷或worker中斷的未知結果保留UNKNOWN，不會自動重送。管理員先核對供應商，再處理該紀錄；不能透過刪除UNKNOWN繞過待確認限制。
- 六款素材為原先核准的M1–M3／F1–F3和服參考截圖，索引在 `data/try-on-assets/garments.json`。與新商品共用六款SKU；預製模特兒穿搭圖另存商品 `outfit_preview_url`，不當作Google商品輸入。
- Google可能改動姿勢或鞋子。腰帶依素材固定搭配；獨立換帶、場景合成與MCP本機已完成，見mcp-try-on-implementation.md。

## 本機啟動

私有 `.env` 設定GOOGLE_CLOUD_PROJECT、GOOGLE_CLOUD_LOCATION、TRY_ON_MEDIA_SECRET（至少32字元）、TRY_ON_PUBLIC_BASE_URL。ADC在 `data/try-on-private/credentials/google-adc.json`，不要提交或放進VITE環境變數。完整容器依賴在requirements.txt。

```sh
docker compose -f compose.yaml -f compose.try-on.yaml up -d --build api try-on-worker lifecycle-worker
docker compose -f compose.yaml -f compose.try-on.yaml ps
docker compose -f compose.yaml -f compose.try-on.yaml logs --tail=30 try-on-worker
```

資料庫需先備份再升版；0011新增獨立ai_try_on schema，0012為另一對話新增商品穿搭圖欄位。不要降版或重匯種子覆蓋現有預約。生命週期worker也掛載私人媒體，以便帳號清理；不要只啟動API而漏掉生成worker。私人媒體是本機磁碟持久化，本輪沒有S3、AWS、Cloud Run或公開部署。

## 驗收證據

- `python -m unittest tests.test_virtual_try_on`：9項provider契約測試通過，0次Google呼叫。
- `tests/verify_try_on.py`：128項真實PostgreSQL／HTTP隔離檢查通過，9次假provider呼叫，0次Google呼叫。涵蓋跨帳號、同意、一次簽章上傳、HEIC、EXIF、無效圖、重試、並行同鍵／不同鍵、額度／日本午夜、UNKNOWN不重送、七天、帳號刪除，以及生成中刪除／替換原圖後不再保存結果。
- React測試及TypeScript／Vite建置通過；完整瀏覽器軟體流程已使用獨立5176／8016、虛構身分和明示的模擬結果驗證。
- 瀏覽器證據：React `docs/qa/try-on-browser-acceptance-2026-10-22.json`，含還原、列表、刪除檢查與截圖。這些模擬結果不是Google結果。
- 先前獨立Google實測：`data/try-on-private/experiments/2026-10-22/google-vto-M1-001.png`，已給使用者看過；人物手勢與鞋子有改動。
- 新網站真實會員流程已完成一張：男生素色全身基準圖＋M1參考截圖，單次Google、sampleCount=1。結果為 `data/try-on-private/experiments/2026-10-22/google-vto-M1-member-001.png`，證據 `member-experiment.json`。已直接貼給使用者；這次保留木屐，但頭部與手臂姿勢仍改變。不能據此無限生圖。

## 本輪服務狀態

**本機會員試穿已啟用並完成一次真實端到端驗收。**

- 另一對話先備份並升0012，匯入六款／兩店共12件庫存。本次build發現收藏對話新增的EXPECTED_TABLES已依賴0013；先備份 `data/retention/backups/pre-try-on-20261022-2244.dump`，再套純新增兩表的0013_saved_looks，使程式與schema一致，沒有回退或改動既有單據／庫存。
- API healthy，schemaVersion=0013_saved_looks、aiGeneration=true；try-on-worker與lifecycle-worker正常運作。既有hold-expiry及payment-reconcile未重建。
- 本次網站job `1dbbd8982df741d1b4ad8e7834dd6cea`：2026-10-22 14:46:35Z開始、14:46:47Z完成，SUCCEEDED。資料庫只有1筆生成任務、1筆成功、合計用量1；畫面剩餘額度4。
- 真實結果1122×1402、1,518,212 bytes，SHA256 `134eea4e086bfec29505fd4a3ae06a2e3d16f6225b7b02df77b2e7123b614d49`。本次輸入是店家合成模特兒素材，使用者要求觀看的實驗匯出與一般會員七天媒體生命週期分開；不對一般會員照片建立實驗副本。
- React真實頁面刷新恢復成功，「我的生成圖」顯示成功及台北時間2026/10/29 22:46:47到期；截圖在React `docs/qa/try-on-google-member-restored-2026-10-22.png`、`try-on-google-member-generations-2026-10-22.png`。
- 最後又用實際Linux容器依賴、0013、專用空庫 `kinu_member_r5_20261022_try_on_check` 跑過128項隔離驗收；0次額外Google呼叫。React60項測試與正式建置通過。
- 女生素材及性別隔離已驗軟體契約；本輪未額外送女生真實Google生成，不宣稱女款品質已驗收。MCP本機已完成；場景、獨立換帶與公開部署未完成。

## 雲端既有設定

專案 `project-b089868a-2341-4678-b6d`，區域us-central1；API與後端ADC已驗證。每月TWD1000、50%／80%／100%提醒已建立，不扣抵免額計算；提醒不是費用硬上限。沒有手動升級付費。


## MCP本輪完成

2026-10-22本機MCP→FastAPI→Google已完成單張真實驗收；0014、90天本人token、獨立每日3次與日本午夜清理均落地。詳見[mcp-try-on-implementation.md](mcp-try-on-implementation.md)。尚未部署Cloud Run／公開HTTPS或安裝外部雲端agent。
