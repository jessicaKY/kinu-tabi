# AI 試穿工作暫停紀錄（歷史快照）

最新狀態：使用者已要求繼續，工作已恢復；下文保留暫停當下的歷史。最新實作與驗收見 [try-on-implementation.md](try-on-implementation.md)。

暫停時狀態：**使用者於 2026-10-22 明確要求「紀錄目前工作做了哪些並且暫停」；已暫停。**

## 已確認的需求

- 先完成網站會員上傳本人照、Google 真實試穿、每日額度、保存／刪除與 React；MCP 後接。
- 既有六款和服參考素材可先用於串接；補齊商品圖不再作為本輪阻擋條件。
- 會員原圖與生成結果分開管理；網站每天 5 次、日本午夜重設，生成結果完成起保存 7 天。
- Google 模型可能改動姿勢、鞋子；不能保證只換衣服。獨立換腰帶及場景合成尚未驗證，不能冒充已支援。
- 另一個對話「查看步驟一至七進度」正在相同工作目錄進行步驟五預約隔離驗收；沒有取得向該對話發送訊息的授權，本輪僅唯讀查看進度，沒有發送訊息。

## 已完成並有實測證據

1. Google Cloud 試用專案：`project-b089868a-2341-4678-b6d`，編號 `231806797310`；計費已連結，未手動升級付費。
2. Google ADC 後端認證完成，試穿 API 及相關設定 API 已啟用。
3. 已建立此專案每月 TWD 1,000、50%／80%／100% 費用提醒，計算不扣抵免額；為提醒，不是自動停用上限。
4. Google `virtual-try-on-001`、`us-central1` 真實送出一次，輸入男生素色全身基準圖及 M1 參考截圖，sampleCount=1，沒有重送。
5. 實際輸出：`data/try-on-private/experiments/2026-10-22/google-vto-M1-001.png`；1122×1402、1,587,042 bytes；SHA256 `a01f9f4de73e90f5ca722cb16600ba549111bc1d149458400b2988ee0d09dd55`。已直接顯示給使用者。人物手勢有改變，鞋子變成赤腳。
6. `experiment.json` 保存輸入／輸出路徑、雜湊、尺寸與實驗界線，不含憑證。
7. `tests.test_virtual_try_on` 的 9 個 provider 測試已通過；這是先前獨立 provider 驗證，**不是下列新增會員 API／worker 的驗收結果**。

## 本輪新增／修改程式（尚未整體驗收）

### 後端

- `migrations/versions/0011_try_on.py`：新增獨立 `ai_try_on` schema，含 sessions、photos、jobs、daily_usage 四張表；使用者隔離、冪等鍵與每日使用量、每人一個處理中／待確認任務的索引。
- `app/try_on.py`：會員 session、短效簽章上傳、照片驗證、原圖刪除、確認生成、任務／歷史／額度查詢、生成圖刪除、短效私人圖片讀取，以及六款試穿素材 API。
- `app/try_on_images.py`：圖片解碼、尺寸限制、HEIC、EXIF 移除、正規化、私有檔案寫入與結果檢查。
- `app/try_on_storage.py`：限定伺服器產生的圖片 ID／路徑、帳號刪除時清理 AI 資料；保持 AI 關閉時也可載入。
- `app/try_on_worker.py`：PostgreSQL 佇列、一次領取／一次供應商呼叫、成功起算七天、失效圖與未完成上傳清理、中斷標為 UNKNOWN 而不自動重送。
- `app/main.py`：僅在 `TRY_ON_ENABLED=true` 時掛載新路由；能力旗標依設定判斷，未設定仍為 false。
- `app/accounts.py`：purge 加入試穿資料清理；schema 不存在時不做任何 AI 刪除。
- `requirements.txt`：新增 google-auth[requests] 2.62.0、Pillow 13.0.0、pillow-heif >=1,<2。
- `requirements-try-on.txt`：獨立 provider 依賴及 Pillow。
- `data/try-on-assets/garments.json` 與六張 M1–M3／F1–F3.jpg：從既有已確認素材建立試穿索引，保留新 preview 商品 ID；沒有重寫既有可預約商品、名稱、訂單或庫存。

### React

- `src/pages/TryOn.tsx`：加入試穿素材載入、session／照片／任務恢復、角色切換時清除不適用照片狀態、真實生成請求與固定腰帶說明、額度／排隊／錯誤訊息；試穿用 preview IDs 不直接當作可預約 SKU 帶入付款。
- `src/lib/domain.ts`：UNKNOWN／DELETED 視為停止自動輪詢的狀態。
- 這次修改後跑過一次 `npm run build`，TypeScript／Vite 成功；**尚未跑本輪前端測試或瀏覽器會員上傳／生成驗收**。
- `Account.tsx` 的「我的生成圖」仍是原實作；排隊／失敗／待確認的呈現與更新機制需要接續補齊。

### 本機環境／隱私

- `.venv-try-on` 已使用 Python 3.13，新增依賴已安裝成功。先前誤用系統 Python 3.9 建立的獨立環境已移至 `/private/tmp/kinu-google-cloud-setup/python39-venv`；本輪沒有修改系統 Python。
- `.gitignore` 新增 `.venv-try-on/`、`data/try-on-private/`；`.dockerignore` 新增 `.venv-try-on`。
- Google ADC 保存在 `data/try-on-private/credentials/google-adc.json`，檔案權限 600、父資料夾 700；不貼出內容、不放進 React、不當成 Firebase Web key。
- 官方 Cloud CLI 590.0.0 在 `/private/tmp/kinu-google-cloud-setup/google-cloud-sdk`；暫存目錄可消失，後續不應依賴其長期存在。

## 尚未執行／不可宣稱完成

- **本對話尚未對開發資料庫套用 0011，未啟動新試穿 worker，未重建或重啟正式本機 API 容器。** 其他對話可能獨立執行 migration，接續前請重新確認實際版本，不能假定仍是 0010。
- 未修改 compose 的試穿服務、私有儲存／素材／憑證掛載；未設定正式執行環境的 `TRY_ON_ENABLED`、媒體簽章秘密或 Google 參數。
- 未在網站 API 啟用會員試穿。先前 provider 的真實實驗不能當作網站整合完成。
- 未對會員本人照片再送出 Google 請求；新增會員功能後沒有新的真實生圖／扣額度操作。
- 本輪新增 schema／會員 API／worker 尚無隔離資料庫測試，尚無多連線競爭、跨帳號、上傳驗證、七天清理、刪除或還原驗收。
- 未部署 S3、AWS 或公開網站；本機私有檔案方案不等於雲端正式儲存已完成。
- 沒有新增收藏後端或 MCP；不得把它們列為完成。

## 恢復時的建議順序

1. 確認另一個對話是否仍在改共用檔案／使用 migration head；比對最新 main.py、accounts.py、compose、React，不覆蓋他人後續修改。
2. 審查本輪新程式，優先處理刪除／替換與 worker 的競爭、原圖驗證錯誤後清理、待確認任務處置、未落地的 session／檔案限制，以及會員刪除／備份還原整合。
3. 建立名稱以 `_try_on_check` 結尾的獨立空 PostgreSQL 測試庫；套 migration、匯入教學目錄，使用注入的虛構身分與假 provider，禁止連 Google 或操作真實會員訂單。
4. 測上傳同意、無效圖／HEIC／EXIF、大小限制、短效簽章／目的隔離、跨帳號讀寫、同鍵重送／不同鍵同時提交、每日五次與日本午夜、worker 不重送、七天保存、原圖與結果獨立刪除、帳號刪除、到期清理。
5. 完成「我的生成圖」狀態呈現與必要的 React 操作；確認試穿選項與可預約 SKU 的邊界，不能偷偷把預覽 ID 改成原商品。
6. 準備 compose 與本機設定，備份後才遷移開發庫並啟動；保護既有預約、庫存、交易與 Firebase 設定。
7. 在隔離瀏覽器環境驗收真正上傳、任務／重整恢復與刪除，再驗目前網站的實際 Firebase 會員身分。任何新 Google 生成應明確說明所用圖片與次數；本次已確認的單次 provider 實驗沒有授權無限制再生圖。
8. 更新 API、啟動 SOP 與最新整合狀態；仍缺項就保持「會員 AI 試穿未完成」。

暫停後不繼續任何開發、部署、服務重啟或圖片生成，等待使用者明確要求恢復。


## 恢復後完成紀錄

使用者要求恢復後，已完成128項隔離驗收、React與瀏覽器軟體驗收、compose私有掛載與worker啟動，並經額外單張授權，透過真實Firebase會員、React、FastAPI、PostgreSQL、worker呼叫Google成功一次。結果已直接顯示給使用者，刷新與我的生成圖保存期限已核對；本機schema0013。詳見最新try-on-implementation.md。原先「尚未完成」段落為暫停當下的歷史，不能作為最新進度。
