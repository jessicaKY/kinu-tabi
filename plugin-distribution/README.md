# KINU TABI 小幫手 2.0.3

本次修正試穿結果展示、短效連結更新與和服腰帶配對；公開 MCP 服務仍回報 2.0.0。原六步預約、公開看圖選款及網站確認付款維持原流程。

## 公開查詢與看圖選款：不需 token

1. 解壓縮，用 Codex 開啟 `kinu-tabi-codex` 資料夾。
2. 將官網「複製安裝指令」貼進 Codex，設定公開連線。保留其他設定，第一次依提示信任此專案。
3. 完全關閉再開啟 Codex，建立新對話，說「幫我查京都和服方案」或「我想看圖選款」。
4. 選款頁確認後，同一對話接續六步；正式報價與付款回官網完成。查詢、選款與草稿不保留庫存或名額。

## 會員草稿、照片與官網 Google 試穿：需要本人 token

1. 沿用官網已建立的有效 token，不用為更新套件重建。
2. 在本機開啟 `mcp.json`，找到 `kinu-tabi → headers → Authorization`，只將 `REPLACE_WITH_YOUR_PRIVATE_TOKEN` 換成本人 token，保留 `Bearer ` 和一個空格。不要修改公開連線 `kinu-tabi-catalog`。
3. 用 Codex 開啟此資料夾，請它執行以下三行。設定程式需要 Python 3.11 以上；只在本機讀取 token，不會印出或重建 token。

```sh
codex plugin marketplace add .
codex plugin add kinu-tabi@kinu-tabi-local
python3 scripts/setup_member.py
```

4. 完全關閉再開啟 Codex，建立新對話，先說：

> 只檢查 KINU TABI 會員 MCP 的 connection_status 與官網 Google 試穿工具。不要上傳照片、不要生圖、不要重建 token，也不要改用 ImageGen。

必須實際看到 `connection_status` 成功、`tryOnAvailable=true`，並有照片上傳／檢查、`create_try_on`、`get_try_on_result` 等會員工具，才算連線完成。套件安裝成功或 token 格式正確，都不是連線成功證據。

`setup_member.py` 建立 `kinu-tabi-member` 會員連線，由本機 helper 讀取同一份 `mcp.json` 的 token。只停用會重複啟動的套件會員入口，以及存在時的舊 `kinu-tabi-cloud` 入口；公開選款、其他 MCP、既有 Plugin 與其設定保持原樣。寫入前保留權限 600 的設定回復點；不把 token 寫進聊天或新增到 Codex 主設定。

需要更新 token 時，在本機同一個 `mcp.json` 修改，重新載入連線。資料夾搬家後，在新位置重新執行上述設定。不要分享已填 token 的資料夾。

官網 AI 試穿只需網站會員登入；在 Codex 呼叫會員試穿才需 MCP token。MCP 生成額度與網站分開，圖片當天日本午夜到期。上傳前另需本人照片處理同意；每次生成先展示實際人物／和服素材、目的與張數並取得確認。工具不可用時停止試穿，不能自動改用 ImageGen。

## 已生成結果沒有出現在聊天

請小幫手沿用原 jobId，執行 `python3 scripts/show_tryon_result.py --job-id <原 jobId>`，把回傳的本機圖片嵌入最終回覆。若仍看不到，立即重新查同一任務的最新連結並在內建瀏覽器開啟確認；不重複生成或扣次。結果保存至日本當日午夜，圖片網址通常五分鐘到期，兩者不同。基本腰帶與加購腰帶均須先核對實際配對素材再確認生成。

官網場景可先查詢並看素材，不扣次；合成需有效本人MCP來源圖、來源與素材檢查通過，另行展示素材並取得生成確認，再使用1次MCP額度。來源或素材檢查未通過時停止，不建立任務或扣次。場景素材不代表實際外拍地點。
