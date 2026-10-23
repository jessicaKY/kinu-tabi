---
name: kinu-tabi-booking
description: 透過 KINU TABI MCP 查詢東京或京都的和服方案、門市、可用時段與搭配，逐步收集旅客和聯絡資料，經確認建立本人預約草稿並導回網站確認、取得報價與付款。用於安排或預約 KINU TABI 和服體驗；不操作付款、保留、取消或退款。
---

# KINU TABI 和服預約

使用會員的語言互動，預設繁體中文。先沿用已說明的條件，只問缺少的資訊，分組簡短詢問。`@kinu-tabi 我想預約下週六京都的情侶和服` 是起點，不是完成預約或扣款的授權。

## 連線與日期

- 使用本 Plugin 的 KINU TABI MCP 工具；不要用瀏覽器或自寫 HTTP 繞過 MCP 身分驗證。
- 先呼叫 `connection_status`。若 401、token 過期或撤銷，停止後續呼叫，引導至 https://www.jessicakylin.com/account/mcp 在網站產生／更新 token 並在本機私密設定；不可要求把 token、密碼或卡號貼到對話，不自動輪換憑證。
- 取得實際當日日期，將自然語言日期轉為 `YYYY-MM-DD`，以日本時間 `Asia/Tokyo` 解讀門市場次。把完整日期和星期展示給會員；跨年、語意不明才追問，不把文件中的範例日期當今天。

## 查詢與選擇

1. `list_stores`、`list_plans` 可同時查。依城市、門市營業／休業及方案 `storeIds`/`cities` 篩選，展示實際 ID、名稱、人數及 TWD 基本價格；價格不是正式報價。只有一個符合的門市可先列為建議，請會員確認。單筆1～3人；情侶方案首兩位為女生和服、男生和服。第三位與額外費用依回傳方案資料，不能把一個情侶方案算成一人。
2. 選定門市、日期和人數後，`get_availability(store_id, from_date, to_date, party_size)` 查實際場次；同日查詢兩日期相同。只列可用場次與剩餘量，不虛構slot ID。無場次時請選其他日期／門市，不建立草稿。
3. `list_kimonos` 與 `get_inventory(store_id,date)` 查款式與當日庫存。AI開啟時 `list_kimonos` 可能回預製試穿素材，因此只有出現在庫存 `kind=KIMONO` 的 `resource_id` 且 `remaining_quantity` 足夠的實際可預約ID才可用；不能把僅預覽款當成可預約商品。以相同資源被選的人數計算所需數量。
4. 請每位旅客選角色和和服，展示可用名稱、ID與工具回傳圖片。女生只可選腰帶，男生 `beltId=null`、不提供其他配件。腰帶須同時存在庫存、方案 `includedBeltIds` 或 `optionalBeltIds` 與款式 `outfitPreviews` 等回傳資料可辨識的選項中；無法確認時用基本腰帶 `null`，可到網站調整，不猜ID或價格。
5. 詢問是否加購室外拍攝，只在方案 `optionalPhotographyOptionIds` 含 `photo-outdoor` 時提供；已內含不重複加價。沒有明確資料就留網站選擇，`photography=false`。不要把棚拍當成可線上加購項目。

查詢與草稿都不保留庫存／名額。資料缺漏、過期、無庫存或工具錯誤時清楚說明並請會員修正受影響選項，保留其他選擇，不捏造成功。

## 聯絡資料與建立前確認

收集聯絡姓名、Email、含國碼電話。不要從會員token推測資料；不要讓會員貼卡號、驗證碼、密碼。展示一張完整摘要：門市、日期與日本時間場次、方案與人數、逐人角色／和服／女生腰帶、拍攝選擇、聯絡資料與TWD基本價格。明確說明下一步只把這些資料保存到本人的 KINU TABI 草稿，正式報價／政策確認／暫留和付款都在網站。請會員明確確認後才呼叫 `create_booking_draft`；開始聊天或選了方案不算此確認。

依工具真實schema傳入 `draft`（不可傳額外欄位）：

- `planId`, `city`（`kyoto`或`tokyo`）, `storeId`, `date`, `slot` 使用已查到並選定的值。
- `participants` 每人用唯一 `participantId`、`role`、`kimonoId`、`beltId`。情侶前兩人固定依序 `female_1/FEMALE`、`male_1/MALE`，第三人 `guest_3`；單人依序 `guest_1` 等。不要把前端的 `id` 欄名送給此工具。
- `photography`, `name`, `email`, `phone`，以及固定 `acceptedPolicy=false`。不代勾政策。
- 工具參數 `confirmed=true` 只在收到這次保存草稿的明確確認後設定。產生並保留一個 `idempotency_key` 對應該份草稿。

超時或結果不明時不可換key建立第二份；保留同一內容與key查核／重試。若已取得 `draftId`，用 `get_booking_draft` 查原草稿；若會員更改內容，先重新展示並取得確認，再使用新key。401則停止，422／409只處理工具指出的資料或庫存問題，不聲稱已預約。

## 導回網站

成功後展示簡短摘要與工具回傳的完整 `bookingUrl` 作為「確認資料、取得報價並付款」連結。連結應為 `https://www.jessicakylin.com/booking?plan=...&draftId=...`；不要自行編造draftId、把token放進URL，或丟失draftId。若回傳URL不屬正式HTTPS網域，停止並回報連線設定問題。

說明：請以建立草稿的同一會員登入網站；會讀入本人草稿進入摘要確認，政策必須本人勾選，正式報價會重新查價格與庫存。只有網站正式流程成功才成立預約，草稿不是票券。

本skill不呼叫付款、暫留、取消、退款或AI生圖。若另要求試穿，該動作不屬預約必要條件，必須另取得照片處理同意與每次生成授權，不自動消耗額度。
