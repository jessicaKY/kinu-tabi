# KINU TABI 本機 PostgreSQL 準備

目前已完成本機 PostgreSQL 16、31 張應用資料表（目錄、預約、交易、退款、票券、物料、通知與會員）、Alembic migration、7 份示範 JSON 匯入及 FastAPI 查詢／正式報價／資源保留 API。React 已於第 4 步接入本機查詢 API；沒有修改 AWS 或建立任何 thread-app 功能。

## 啟動

本機使用 Colima 提供 Docker Engine。若 Docker Engine 已運作，不必再次啟動。首次安裝需求與完整排錯請看上層「啟動服務的手把手SOP.md」。

```sh
colima start --cpu 2 --memory 2 --disk 20
cd /Users/jessicalin/codex/week19/kinu-tabi-backend
docker compose up -d --wait db
docker compose run --rm --build migrate
docker compose run --rm migrate python -m app.check_database
```

`.env` 已於本機建立，密碼隨機產生且不寫入文件。新環境先複製 `.env.example` 為 `.env`，再設定本機密碼；不要覆蓋現有 `.env`。Compose 不需要在主機安裝 Python 套件。

## 連線與資料保存

- 主機：127.0.0.1；連接埠：55432（只綁定本機）。
- 資料庫與使用者：kinu_tabi；密碼僅保存在本機 `.env`。
- 容器內連線：db:5432；與主機連接埠不同。
- Docker named volume 保存資料，`docker compose stop db` 不會清除資料。
- 不使用 `docker compose down -v` 作為重啟方式，該操作會刪除資料卷。
- PostgreSQL 初始化後，單改 `.env` 密碼不會同步修改既有資料庫密碼。
- 移除／重建 Colima 虛擬機可能遺失其內資料卷，先備份。

## 資料表與 JSON 對應

| JSON | 資料表 |
|---|---|
| stores.json | stores |
| plans.json | plans、plan_stores、plan_belts、plan_photography_options |
| kimonos.json | kimonos |
| belts.json | belts |
| photography-options.json | photography_options、photography_option_stores |
| inventory.json | kimono_inventory、belt_inventory（依 itemType 分流） |
| slots.json | slots |

JSON 使用 camelCase，資料庫使用 snake_case，匯入工具明確轉換欄位及日期／時間型別。ID 維持原 JSON 的文字 ID。關聯表用外鍵與複合主鍵避免重複或無效商品關聯；方案內含與選配以 is_included 區分。庫存依種類分兩張表，避免 itemId 同時指向和服或腰帶而無法建立真正外鍵。

資料庫目前會拒絕負價格、負庫存、負容量、無效商品角色、無效外鍵、重複門市商品與重複時段。營業時間及方案人數有基本一致性限制。商品未補圖時 image_url 允許空值；現場洽詢攝影可無價格。

預約日期與到店時間採 Asia/Tokyo 的 date、time，資料庫連線時區為 UTC。後續保留到期、付款等絕對時間使用帶時區 timestamp；AWS 位於 Sydney 不影響日本預約時間。

第 5 步 migration `0002_quotes_holds` 新增 booking_drafts、pricing_quotes、resource_holds、hold_items 四張表，保存實際操作產生的草稿、不可變報價與保留，沒有新增 JSON 或預先填入假預約。以已驗證 Firebase UID 隔離本人資料，已實作同店同日交易鎖與全員原子資源保留。第6步已補上本人預約與Sandbox付款；第6步亦已補上會員同步與有條件刪帳；SMTP與外部驗收限制見最新清單。

## 本機驗證結果

- Colima、Docker CLI、Compose 已安裝；保留既有 Docker 設定並加入 `/opt/homebrew/lib/docker/cli-plugins` plugin 目錄。
- PostgreSQL 容器 healthy，只監聽 `127.0.0.1:55432`；版本 `0010_captured_amount` 已套用。
- 步驟 1 建表時均為空表；步驟 2 已匯入資料，筆數如下。另有 Alembic 版本追蹤表。
- 原始0001建庫當時曾在隔離庫驗證upgrade → downgrade → upgrade。後續版本含禁止回退的交易／物料紀錄，本次只驗證空白隔離庫upgrade至0010，不宣稱最新版可downgrade，也不回退網站資料庫。
- `tests/verify_schema.py` 已更新為目前台幣結構：驗證合法 TWD、拒絕 JPY／USD、負價格／庫存／名額及錯誤關聯等；本次21項無效寫入均遭拒，31張應用表的測試資料全部回滾；結果見前五階段修補紀錄。測試只允許連線到名稱以 `_schema_check` 結尾的測試庫。
- 開發資料庫重複執行 upgrade head 成功，沒有再次建表。

## 步驟 2 示範資料匯入

首次建立資料表後執行；日常重啟不用再匯入：

```sh
docker compose run --rm --build migrate python -m app.seed_database
docker compose run --rm migrate python -m app.check_database
```

Compose 將主機 `data/seeds` 以唯讀方式掛載到工具容器，讀取目前的 7 份 JSON；資料檔不打包進 image。匯入工具不會修改 JSON。

| 資料表 | 首次匯入筆數 |
|---|---:|
| stores | 2 |
| plans | 3 |
| plan_stores | 6 |
| plan_belts | 9 |
| plan_photography_options | 5 |
| kimonos | 6 |
| belts | 3 |
| photography_options | 3 |
| photography_option_stores | 6 |
| kimono_inventory | 12 |
| belt_inventory | 6 |
| slots | 870 |

共 931 筆，包含從 JSON 拆出的關聯資料。時段為日本日期 2026-10-21 至 2026-11-19。往後執行時，已過日期的時段不再新增；不刪除既有歷史時段。若整份時段均過期，整批拒絕匯入並提示更新時段資料，不自動編造新日期。

### 重複執行與失敗處理

- 只插入缺少的主鍵，不更新或刪除任何既有記錄。`inserted` 是新增筆數，`preserved` 是原記錄已存在、予以保留的筆數。
- 已修改的價格、商品圖片、上下架、庫存、時段容量與方案關聯皆保留；修改 JSON 再執行，不會更新既有資料。日後另由後台／受控更新工具管理，不提供強制重設參數。
- 7 份檔案先檢查關聯，再於單一資料庫交易匯入 12 張表；任何錯誤整批不提交。重複匯入以 advisory transaction lock 串行處理；這不是預約庫存鎖，尚不能靠此防止預約超賣。
- 同一門市日期時段已存在，但 JSON 換了另一個 ID 時，唯一限制會拒絕整批匯入，不會留下互相矛盾的時段。
- 匯入錯誤時修正資料再執行即可，不使用刪表、清空資料卷或 migration 回退處理。
- 商品圖仍為 null，不冒充有可用的 AI 試穿商品圖；棚拍價格仍為 null，不當成免費攝影。

獨立空白測試庫的 `tests/verify_seed_import.py` 已驗證跨檔關聯、12 表筆數、匯入後期失敗完整回滾、拒絕無效關聯、過期日期、重複匯入，以及保留已修改庫存／時段／價格／關聯。測試庫名稱必須以 `_seed_schema_check` 結尾；測試拒絕對非空資料庫執行。

## Migration

```sh
docker compose run --rm migrate alembic current
docker compose run --rm migrate alembic history
docker compose run --rm migrate alembic upgrade head
```

日常重新啟動可重複執行 upgrade head，已完成的版本不再執行。不可修改已套用的 migration 來改正式結構；新增下一個版本。downgrade base 會刪除本版本的全部資料表，不是重啟指令，不要在有資料的資料庫執行。

## 下一步

步驟 3 查詢 API 與步驟 4 React 資料串接已完成；驗證紀錄見 `../kinu-tabi-react/docs/step-4-progress.md`。正式報價與資源保留核心已實作，但攝影金額依名稱判斷的缺陷已由順序二修正，完整整合驗收仍待完成；Sandbox付款已接通、AWS RDS尚未部署；雲端仍依 Word 的私有 RDS 與 Secrets Manager 規劃，不能把本機 Docker 帳密直接當成雲端設定。

## 步驟 3 查詢 API

```sh
docker compose up -d --wait --build api hold-expiry payment-reconcile lifecycle-worker
curl --fail http://127.0.0.1:8000/api/health
```

互動測試文件：`http://127.0.0.1:8000/docs`。所有路由、欄位、參數及錯誤格式見 [API.md](./API.md)。API_PORT 預設 8000，可於本機 .env 改成未占用的連接埠，不改其他專案設定。

提供門市、方案、和服、腰帶、攝影與接待排程等公開查詢，GET 的資料庫交易強制唯讀。排程是未來可安排的到店時間，不是使用者預約；870 筆＝30 天 ×（淺草 15 場＋祇園 14 場），每場設定容量 6 人。原查詢階段未建立訂單；目前交易表已存在，僅由實際操作產生預約／訂單，種子匯入不會填入假成功訂單。

第 5 步已改為計算有效保留後的 remainingCapacity；第5步當時bookingEnabled=false；第6步已改true，payment另依Sandbox設定。52 項 HTTP 查詢／錯誤檢查，以及 CORS、唯讀限制、停用資料、資料庫變更反映、日本時間／容量／休業日篩選，已於獨立測試庫通過。測試不改寫開發資料庫。

## 第 5 步核心實作與待修補項目

已提供本人草稿、後端台幣正式報價、10 分鐘全員保留、本人取消與背景到期清理。合約與安全邊界見 [API.md](API.md)，測試與瀏覽器紀錄見 [第 5 步完成紀錄](../kinu-tabi-react/docs/step-5-progress.md)。同款商品按門市／日期扣量，場次按人數扣量；報價不占資源。

日常啟動 `docker compose up -d --wait api hold-expiry payment-reconcile lifecycle-worker`。背景程序失效時，可先 `docker compose logs --tail=40 hold-expiry`，再 `docker compose up -d hold-expiry`。手動補做一次清理可執行 `docker compose run --rm migrate python -m app.expire_holds`；查詢正確性不依賴它，過期 HELD 在到期當下已不再占用。

61 項第 5 步檢查（含多連線競爭）、52 項原查詢回歸均在隔離測試資料庫通過，沒有在開發庫寫入測試預約或付款。Firebase JWT 驗證測試使用本機測試金鑰與注入的測試身分，正式容器沒有略過驗證的環境開關。第6步已補上撤銷／停權查核與TapPay Sandbox；有條件會員刪除及資料庫外刪除紀錄已加入第6步，外部Firebase刪帳未用真實會員試作。

## 第 6 步與最新價格（2026-10-21）

已完成 Sandbox 訂單／付款查核、Firebase 即時會員／撤銷驗證、本人預約列表與詳情。網站只顯示 NT$；經典12,000、情侶22,000、外拍15,000，加一位7,000、腰帶300、加購室外攝影3,000。棚拍維持現場洽詢。新契約使用 priceTwd／additionalGuestPriceTwd；先前 JPY 說明為歷史階段，最新以 [API.md](API.md) 為準。

新增0003付款資料、0004台幣目錄、0005授權狀態三個migration，不修改舊migration。付款授權經Record API核對成功即成立預約，畫面標示「已授權、待請款」；日後查核請款只更新原單，不重扣或重建預約。付款結果不明持續占資源。

背景服務需同時啟動 hold-expiry、payment-reconcile 和 lifecycle-worker。啟動 SOP 與 [第6步紀錄](../kinu-tabi-react/docs/step-6-progress.md) 有完整指令與限制。Sandbox測試庫和開發庫分開，未在開發庫填入假交易。


## 第六步生命週期已部署

會員／QR／取消退款／物料／後台與有條件刪帳已接通。SMTP尚待設定，不把通知佇列視為已寄。完整目前狀態以 [36項清單](../kinu-tabi-react/docs/step-6-continuation.md) 與 [API.md](API.md) 為準。新增lifecycle-worker必須一起啟動；不要重匯JSON或清除資料卷。銀行已請款不等於已撥款入帳。

目前前五階段的修補請以 [執行順序紀錄](../kinu-tabi-react/docs/repair-sequence-progress.md) 為準；歷史測試通過不代表新增需求或後續變更已全部驗收。
