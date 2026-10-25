---
name: kinu-tabi-tryon
description: 使用 KINU TABI 會員 MCP 的官網 Google AI 和服試穿，檢查會員連線與額度、處理本人照片並查詢生成結果。使用者提到官網試穿、本人穿和服的效果或比較試穿時使用；不處理一般圖片創作，不取代六步預約。
---

# KINU TABI 官網 Google 試穿

使用者在 KINU TABI 預約／選款情境要求「試穿」「看我穿會怎樣」「兩套一起比較」，先走本會員 MCP 流程。

## 確認真正載入的工具

1. 尋找會員 MCP 的 `connection_status`。本機設定名稱通常是 `kinu-tabi-member`；以當次實際工具清單為準，不因套件已安裝或 token 格式正確就聲稱連線成功。
2. 呼叫 `connection_status`，確認成功且 `tryOnAvailable=true`。確認同一會員連線提供 `list_kimonos`、`prepare_member_photo_upload`、`validate_member_photo`、`list_member_photos`、`create_try_on`、`get_try_on_result`、`delete_member_photo`。
3. 工具未載入、401、token 失效或服務不開放時，停止會員試穿，說明實際阻塞並保留已選資料。不繞過 MCP 身分驗證、不自行重建 token、不要求把 token 貼進聊天。可引導在本機依 README 執行 `python3 scripts/setup_member.py`，重載後再確認。
4. 只有公開目錄／選款工具時，仍可查詢及選款，不能生成本人試穿。**官網試穿不可自動轉用 ImageGen、image_gen、其他生圖服務或自製合成圖。** 即使照片已附上、要求比較兩套，也不得改走 ImageGen。

## 只驗證連線與工具時

要求「先檢查」「不要生圖」時，只查 `connection_status` 與實際可用的工具清單並回報。不得準備上傳、驗證照片、建立生成任務或以生成測試工具是否能用。工具可用不等於完成真實生圖驗收。

## 照片與每次生成的確認

- 沿用已明確選定的方案、每位旅客角色與搭配，只問缺少的必要欄位。試穿不是預約必要步驟。
- 從 `list_kimonos` 取得實際可用的試穿素材／ID；公開選款圖不是本人生成結果。女生僅腰帶可選、男生無可選配件，情侶照片與任務各自獨立。遵守工具 schema；`create_try_on` 未提供腰帶欄位時，不承諾可精確更換加購腰帶。
- 上傳前取得本人對指定照片儲存及送至 Google 處理的同意。展示本次實際人物照片、和服素材、生成目的與張數，取得每次生成的明確確認；只提供照片或選款不代表生成授權。
- 比較兩套列為兩次獨立試穿，先確認素材、張數及 MCP 額度。不可用一次 ImageGen 並排圖取代兩次官網任務，也不可因本 skill 自動取得生圖授權。

## 透過會員 MCP 試穿

1. 同意後使用 `prepare_member_photo_upload`，按回傳的一次性 `uploadUrl` 直接 PUT 本人選定檔案，再使用 `validate_member_photo`。這是工具授權的單次檔案傳送，不自行直連會員 API；不用假的 sessionId/photoId，不公開原始照片網址。
2. `list_member_photos(plan_id)` 可找回本人有效照片識別；不重複上傳已可用照片。保持每人的 participant/session/photo 對應。
3. 確認此次生成授權後呼叫 `create_try_on`，使用實際欄位與固定 `idempotency_key`。同一操作逾時或結果未知時保留 key，不重新送一筆扣次任務。
4. 保留 jobId，用 `get_try_on_result` 查詢；等待時 `include_image=false`，成功後才用 `include_image=true` 展示實際結果。查結果不重新生成。
5. 只有該會員 MCP 回傳的圖可稱為「KINU TABI 官網 Google 試穿結果」。說明 MCP 額度與網站分開、結果於當天日本午夜到期；不編造成功、保真或庫存證據。

刪除本人 MCP 原始照片須另有明確要求與確認，才呼叫 `delete_member_photo`，不因驗收或清理自行刪除。預約回原 booking skill 的六步與網站確認付款，不因試穿成立預約或保留庫存。
