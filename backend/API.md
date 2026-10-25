# KINU TABI 本機 API｜第 6 步

更新：2026-10-21。本機 `http://127.0.0.1:8000`，互動文件 `/docs`。React 位於 5173。資料讀寫 PostgreSQL，不把 JSON 當執行時資料庫。Sandbox 與正式金流分開，本階段只允許 Sandbox。

## 已確認的台幣價格

| 項目 | 含稅示範價 |
|---|---:|
| 經典／1人 | NT$12,000 |
| 情侶／2人 | NT$22,000 |
| 外拍／1人，含室外攝影 | NT$15,000 |
| 加一位旅客 | NT$7,000 |
| 每件造型腰帶 | NT$300 |
| 每筆加購室外攝影 | NT$3,000 |
| 棚拍 | 現場洽詢，價格 null，不能在線上付款 |

以上依使用者確認設定，並非實際商家報價。新目錄使用 priceTwd／additionalGuestPriceTwd；全站只顯示台幣 NT$，不提供換匯或並列價格。

## 回傳與權限

2026-10-22 規則更新：所有會員功能均須註冊、登入並完成信箱驗證，涵蓋收藏與比較、本人照片上傳、AI 試穿與場景生成、個人生成圖、私人預約草稿／正式報價／付款／預約與票券／取消退款、帳戶管理與 AI 小幫手連線憑證。公開方案、門市、搭配展示、外拍比較、時段查詢與預約表單的本機挑選不受影響；登入、註冊、寄送與重新檢查驗證信、重設密碼及登出仍可使用，避免無法完成驗證。AI／收藏／MCP 尚未啟用，日後新增端點必須沿用 `Depends(member)`，不得只在前端檢查。

回傳 `{data,meta:{isDemo:true,currency:"TWD",timezone:"Asia/Tokyo",capabilities}}`。catalogRead／bookingDraft／quote／inventoryHold／booking／orderRead 已開放；payment 只在後端 Sandbox 設定完整且明確啟用時為 true。account／voucher／cancellation 已開放；looks／mcp／aiGeneration 仍未串接後端，不能由單一 booking 能力誤開其他服務。

所有私人草稿、報價、保留、訂單及預約均要求 Firebase Bearer ID token 與已驗證信箱。後端驗證 RS256 簽章、kid、aud、iss、exp、iat、sub、auth_time，再以 Firebase accounts:lookup 查核本人、信箱、停權及 validSince 撤銷界線。Google 服務不可用時拒絕操作，不跳過驗證。服務端不收 Firebase 密碼；前端 SDK 處理登入／註冊／寄信，刪帳另需重新驗證且無未結事項。

無效輸入 422；未登入 401；信箱未驗證 403；非本人／不存在 404；價格、版本、名額與冪等衝突 409；資料或驗證服務不可用 503。錯誤只有 code／message／欄位，不回原始 body、卡片、Prime、SQL 或金鑰。

## 公開 GET

| 路徑 | 參數／用途 |
|---|---|
| `/api/health` | DB、migration、功能能力 |
| `/api/stores`、`/api/stores/{id}` | city=tokyo／kyoto；只讀啟用門市 |
| `/api/plans`、`/api/plans/{id}` | city、storeId、kind=SINGLE／COUPLE、keyword；含兩城市與內含／選用關聯 |
| `/api/kimonos`、`/api/kimonos/{id}` | gender=FEMALE／MALE、storeId |
| `/api/belts`、`/api/accessories` | storeId、kimonoId；category 僅 BELT，男生無腰帶 |
| `/api/photography-options` | storeId；棚拍 bookingMode=ON_SITE_ONLY，不能當免費 |
| `/api/stores/{id}/availability` | from／to 日本日期，最多30天；partySize=1–3，扣有效保留的 remainingCapacity |
| `/api/stores/{id}/inventory` | 必填 date；同門市、同日商品總量與 remainingQuantity |

公開 GET 強制唯讀，查詢不保留資源。870 筆是 30 天接待排程，不是預約；同款多件按 quantity 計算。商品按整天扣占、時段按實際旅客人數扣占。HELD 未到期、PAYMENT_PENDING、CONFIRMED 都占資源；到期未付款 HELD 即刻排除，不依賴清理速度。availabilityType=LIVE_HOLD_AVAILABILITY，bookingEnabled=true；payment 另依 capability，前端以 capability 決定功能。

## 本人草稿與報價

| 方法 | 路徑 | 契約 |
|---|---|---|
| POST | `/api/booking-drafts` | 完整草稿，Idempotency-Key；回 draftId、version |
| GET | `/api/booking-drafts/{id}` | 本人草稿，重新載入須再次確認政策 |
| PATCH | `/api/booking-drafts/{id}` | 完整草稿＋目前 version；相同內容重送安全，變更遞增版本 |
| POST | `/api/pricing/quote` | `{draftId,version}` → quoteToken、currency:TWD、lineItems、total、expiresAt |
| POST | `/api/availability/holds` | `{draftId,quoteToken}`＋Idempotency-Key；原子保留全員資源 |
| GET | `/api/availability/holds/{id}` | 原保留狀態、serverTime、expiresAt、本人 draft 與原 quote；不續期 |
| DELETE | `/api/availability/holds/{id}` | 取消未付款保留；待確認／已成立不可直接釋放 |

草稿：planId、city、storeId、date、slot、participants、photography、name、email、phone、acceptedPolicy。participants 為 1–3 筆 `{participantId,role,kimonoId,beltId?}`，不收 size、價格或未驗證 AI 圖片識別。情侶首兩人為女生、男生；男生不得帶腰帶。

報價以目前 DB 計算套餐一次、第三人費、腰帶與攝影。已包含的服務列0元明細，不重複加價；草稿與報價不占資源。報價／保留最長10分鐘，均不超過場次開始。價格或版本變更／失效時重報價。舊報價保留原幣別和金額，網站不再顯示或使用它付款，須取得新台幣報價。

交易順序為會員鎖 → 草稿／報價驗證 → 門市與日期交易鎖 → 全員庫存／名額檢查 → 一次寫入 hold 與 hold_items。缺一項就整筆失敗；重送不重扣、不延長。

## 本人付款與預約

| 方法 | 路徑 | 契約 |
|---|---|---|
| POST | `/api/bookings` | 唯一付款入口；holdId、quoteToken、prime、contact、cancellationPolicyVersion、acceptedCancellationPolicy＋Idempotency-Key |
| GET | `/api/orders/by-hold/{id}` | 即使瀏覽器遺失 orderNo，也能查回本人原單或 null；不送付款 |
| GET | `/api/orders/{orderNo}` | 本人訂單；依查核節流讀取原交易，不會再扣款 |
| GET | `/api/bookings` | 本人最近100筆已成立預約 |
| GET | `/api/bookings/{bookingNo}` | 本人預約、門市、開始時間、旅客、總價與 paymentStatus |

contact 必須和報價一致；姓名／email 最長40字，電話為含國碼的 E.164 格式。取消政策版本為2026-10-19。價格及幣別只取伺服器 quote，拒絕自填 amount／currency。Prime 僅用於一次 TapPay 呼叫，不寫 DB、冪等 hash、日誌或瀏覽器交易快取；不儲存卡號、CVV 或 card_secret。

付款先提交唯一 payment_orders 與 PAYMENT_PENDING 保留，再呼叫 TapPay。每個 hold 最多一單；同鍵重送或換鍵重送同一 hold，都不會再次付款。程式若在送出前後中斷，採原銀行交易識別反查，不重送 Pay by Prime。

只信任後端 Record API 反查並比對 order_number、bank_transaction_id、merchant_id、amount、currency、rec_trade_id。單獨的 Pay by Prime 回應、前端網址或通知不能判定成立。

| 經核對的 Record 狀態 | 本站狀態與處理 |
|---|---|
| 0 AUTH | AUTHORIZED：成立正式預約，同一保留轉 CONFIRMED；畫面「已授權、待請款」 |
| 1 OK | PAID：畫面「已請款」；沿用原預約，不再建立或扣款 |
| 4 PENDING／查無紀錄／網路錯誤 | PAYMENT_PENDING：持續占資源、只查原單 |
| -1 ERROR／5 CANCEL，尚未成立預約 | FAILED：不建立預約，釋放保留 |
| 金額／幣別／商店不符、重複紀錄、退款或授權後異常 | REVIEW_REQUIRED／REFUND_REQUIRED：停用重付，保留資源供人工查核 |

「授權查核成功即成立預約，清楚標示待請款」已由使用者確認。付款結果不明時，不能只因10分鐘到了就釋放。背景 `payment-reconcile` 每15秒找待查單，同單至少間隔45秒再呼叫 Record API，永遠不呼叫扣款入口。公開 callback、3D／外部錢包轉址不在本機非3D方案內，不能透過網址／偽造通知改付款狀態。

## 啟動、範圍與來源

```sh
docker compose run --rm --build migrate alembic upgrade head
docker compose up -d --wait --build api hold-expiry payment-reconcile lifecycle-worker
```

目前31張應用資料表，最新migration為0010_captured_amount；新增權限、退款、票券、物料、通知與會員資料。仍為原7份JSON。草稿／交易資料由實際操作產生，不預填假成功預約。來源只允許127.0.0.1:5173與localhost:5173；私密環境檔不進image，Partner Key不放VITE變數。

本步已開放Sandbox退款執行、動態QR／門市核銷、有條件帳戶刪除及門市後台。SMTP未設定，通知尚未實寄；正式金流、AI或AWS未開放。圖片仍待補，排程仍至2026-11-19，不會自動延長。

驗證見 [第6步紀錄](../kinu-tabi-react/docs/step-6-progress.md)。官方依據：[TapPay付款與查單](https://docs.tappaysdk.com/tutorial/zh/back.html)、[授權／請款狀態](https://docs.tappaysdk.com/tutorial/zh/reference.html#record-status)、[Firebase會員查核](https://firebase.google.com/docs/reference/rest/auth#section-get-account-info)。


## 第六步擴充契約（0010）

所有下列私人端點要求已驗證會員；admin端點另以staff_grants核對門市與退款權限。管理員不因瀏覽器自填Email而產生，由`python -m app.bootstrap_staff`明確綁定BOOTSTRAP_ADMIN_EMAIL對應的最近已驗證會員UID。

|方法|路徑|用途|
|---|---|---|
|GET／PUT|`/api/account`|本人會員資料／同步|
|POST|`/api/account/deletion-check`|檢查未結預約、付款退款、保留及人員權限|
|DELETE|`/api/account`|五分鐘內重新驗證、確認刪除；Firebase結果不明維持待處理|
|GET|`/api/orders`|本人所有交易，含未成立預約的待全退單|
|GET|`/api/bookings/{no}/cancellation-quote`|後端取消試算|
|POST|`/api/bookings/{no}/cancel`|鎖內重算比對、冪等取消及建立退款申請|
|GET|`/api/bookings/{no}/voucher`|五分鐘動態票券，只存hash|
|GET|`/api/admin/me`|本人授權門市及能力|
|GET|`/api/admin/orders`、`/api/admin/bookings`、`/api/admin/bookings/{no}`|交易、預約、詳情／聯絡資料／稽核|
|POST|`/api/admin/bookings/{no}/cancel`、`/weather-cancellation`|商家取消／攝影部分取消|
|POST|`/api/admin/bookings/{no}/refunds`、`/api/admin/orders/{no}/refunds`|執行已決定的退款；不是前端指定金額|
|GET|`/api/admin/refunds/{id}`|銀行退款進度查核|
|POST|`/api/admin/bookings/{no}/check-in`|本人報到、身分核對及到場旅客|
|POST|`/api/admin/vouchers/redeem`|同時比對bookingNo與QR，一次核銷|
|GET／POST|`/api/admin/inventory`|逐件查詢／新增|
|GET／PATCH|`/api/admin/inventory/{id}`|逐件狀態查詢／維護|
|GET|`/api/admin/inventory-summary`|指定日本日期總量、占用與可用|
|POST|`/api/admin/inventory-transfers`|無有效承諾物料的門市調撥|
|POST|`/api/admin/bookings/{no}/rentals`、`/api/admin/rentals/{id}/return`|出借／歸還|
|GET／POST|`/api/admin/slots`|日期查詢／新增接待與攝影場次|
|PATCH|`/api/admin/slots/{id}`|容量與開放狀態，不得壓低既有承諾|
|GET|`/api/admin/catalog/{category}`|plans／kimonos／accessories／photography-options／stores|
|PATCH|`/api/admin/catalog/{category}/{id}`|名稱、啟用及適用項目價格；既有成交快照不改|

退款：保存唯一bank_refund_id後才送出；受理不等於成功。Record不含trade_history時另查`/transaction/trade-history`，核對交易ID、幣別、動作、金額及成功／pending。Sandbox History的901是TWD內部數字代碼，不出現在網站。付款狀態與capture_status、captured_amount分開，未知金額為null；退款後不能以原訂單總額冒充實際請款。銀行撥款尚無對帳來源。

會員取消：開始前超過七天全退，七天含界線內不退；提交時重新計算。商家取消退剩餘可退；天候取消攝影退3000，保留租借及票券。付款結果不明不重送。QR失效／已用、錯店／錯預約、超時未報到均不能核銷。

lifecycle-worker處理未到場、通知佇列及受管備份十天清理；API啟動重套資料庫外刪除journal，備份還原不可復活已刪帳戶。SMTP缺設定不標SENT；DATA回應不明轉人工查核而不自動重寄。設定與還原操作見根目錄SOP。


## 攝影計價修補（順序二）

新正式報價快照保存photographyOptionIds與photographyRefundAmount；依photo-outdoor識別攝影服務，加購取資料庫攝影價格，內含取方案既定拆分。不以中文名稱／明細文字分類。零元攝影也須檢查並占用攝影名額；無攝影的方案／腰帶即使名稱含「室外」也不計攝影費。既有快照不回寫，天候退款按原成交拆分，舊快照仍有相容判斷。詳見修補順序紀錄的19項專項與163項回歸驗證。


## 2026-10-22 收藏與造型比較

所有端點要求本人 Firebase Bearer token、已驗證信箱及未刪除帳號。Capability `looks=true`。資料庫 additive migration `0013_saved_looks`；不需要重新匯入種子。

| 方法／路徑 | 功能 |
|---|---|
| POST `/api/looks` | 保存搭配；必須提供 8～128 字元 `Idempotency-Key` |
| GET `/api/looks` | 本人收藏，建立時間新到舊；換裝置以相同 UID 讀回 |
| GET `/api/looks/{id}` | 本人單一收藏與目前價格、有效圖片網址 |
| DELETE `/api/looks/{id}` | 取消收藏；重複刪除可重送，原圖與生成圖不刪除 |
| POST `/api/plans/compare` | `{"lookIds":["本人收藏ID1","本人收藏ID2"]}`；2～3 個不同本人收藏 |

保存 body 範例：

```json
{"planId":"plan-classic","participants":[{"id":"guest_1","role":"FEMALE","kimonoId":"kimono-female-202610-f2","beltId":"belt-red"}]}
```

每位可選 `generationId`，須為本人有效成功結果且和服／角色一致。`photoId` 相容欄位會忽略，不存入收藏。不可提交價格、owner、圖片 URL 等額外欄位。男生不能選腰帶；情侶前兩位為女生與男生。

回應含 `id/lookId`、`planId`、`participants`（含商品名稱）、`price/total`（目前小計）、`savedPrice`、`priceChanged`、`currency=TWD`、`available`、`issues`、`details`、`images`（CATALOG／GENERATED）與 `generations` 狀態。下架商品保留文字但 `available=false`、`price/total=null`；不得把 null 當免費。生成圖網址每次讀取重新簽發，圖片到期／刪除不刪搭配。

相同內容跨請求防重複，原請求 key 改內容回 409；已刪除收藏的舊 key 不會復活資料。跨會員 ID 一律 404，不提供他人內容。私人回應 `Cache-Control: private, no-store`。比較不建立草稿、保留、訂單或付款；預約仍需正式報價及庫存查核。

驗收見 `docs/saved-looks-acceptance-2026-10-22.json`，實機範圍說明見 React `docs/saved-looks-progress-2026-10-22.md`。


## 2026-10-22 網站照片格式與扣次規則更新

`/api/account/generation-usage` 的 website 現回 `{used,reserved,remaining,limit:5}`，`remaining=5-used-reserved`。新網站生成確認後只增加 reserved，成功保存結果才轉成 used；確定失敗／未開始取消則釋放 reserved。UNKNOWN 維持暫占且不可重送，供管理者用 `app.resolve_try_on` 查核；不會自動呼叫 Google 重試。任務回應新增 `quotaState`（LEGACY／RESERVED／CHARGED／RELEASED）。跨日本午夜完成仍結算原 quota_date。既有任務和歷史 used 保留 LEGACY，不回算；MCP 每日 3 次原記帳方式不變。

照片驗證只確認真實格式、大小、靜態單張、可解碼、尺寸、HEIC 轉 JPEG、方向與 EXIF 移除，不判斷人物姿勢或生成品質。上傳與格式檢查不占生成額度。網站任務 PROCESSING 或 UNKNOWN 時不可移除或替換原圖／刪除任務；排隊取消可釋放暫占，已成功結果刪除不退款次數。

本次 migration `0016_website_quota` 與商品圖片分支已合併至 `0017_merge_catalog_quota`。詳見 React `docs/try-on-photo-quota-2026-10-22.md`，包含未定結果的操作方式及完整測試／部署範圍。此節為最新政策；先前「確認提交即扣次」的歷史描述不適用新網站任務。
