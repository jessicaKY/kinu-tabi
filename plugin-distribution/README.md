# KINU TABI Codex Plugin 安裝與使用

這份下載包包含可安裝的 Plugin、MCP 連線設定與 Booking Skill。請保留解壓後的整個 `kinu-tabi-codex` 資料夾；不要只開其中的 SKILL.md 或把舊網站資料夾當成 Plugin。

## 安裝

1. 登入 https://www.jessicakylin.com/account/mcp，建立或更新本人 token。不要貼進對話、截圖或提交到 Git。
2. 解壓ZIP，以 Codex 開啟 `kinu-tabi-codex` 資料夾。內含 `.agents/plugins/marketplace.json` 與 `plugins/kinu-tabi/`，是本機 Plugin 市集。若系統隱藏點開頭的檔案，仍須保留它們。
3. 完全退出並重新開啟 Codex／支援本機 Plugin 市集的 ChatGPT 桌面程式，在 Plugins 目錄選擇 **KINU TABI 本機套件**，安裝並啟用 **KINU TABI**。不同版本的入口名稱可能不同；若未出現，確認開的是解壓根資料夾且程式支援本機 Plugin 市集，不要只輸入一個資料夾超連結。
4. 在 Plugin 的連線／驗證設定私密輸入會員token（Bearer，不是Firebase登入token）。新版使用 `mcp.json` 的API-key/Bearer驗證設定；憑證不包含在下載包中。
5. 若使用僅支援舊 `.codex-plugin`/`.mcp.json` 的版本，先在自己的電腦終端執行 `python3 configure_legacy_token.py`，依隱藏提示輸入token，再安裝或重新整理Plugin。腳本只更新這個解壓套件裡的舊設定，不修改系統／其他Plugin；本機檔案會含本人憑證，不可再分享這個資料夾。要分享請重新下載乾淨ZIP。新版若有原生連線設定，優先使用原生設定，不需執行腳本。
6. 新對話輸入 `@`，從清單選 **KINU TABI**（識別名稱 `kinu-tabi`），再輸入「我想預約下週六京都的情侶和服」。以UI實際標記為準；單純文字 `@kinu-tabi` 或資料夾連結不保證Plugin已載入。

## 使用流程

小幫手依序確認城市／門市、日期／人數、方案、實際可用時段、各人的和服與女生腰帶、拍攝及聯絡資料。你確認摘要並同意保存後，才建立本人的預約草稿。最後點「確認資料、取得報價並付款」，用同一會員登入網站，檢查資料與政策，取得正式報價後自行付款。查詢和草稿不保留名額或庫存。

沒有可用時段、款式或token失效時會停止並說明原因，不會自動付款或重複建立。付款、暫留、取消、退款與AI試穿都不會因預約對話自動執行。

## Token 失效

在會員中心更新token後，請同步更新本機Plugin連線；不用把新token告訴聊天機器人。若同一台電腦以前手動設定了 `kinu-tabi-cloud`，請明確選擇新Plugin的連線，避免沿用舊token。不要擅自刪除其他連線。

套件版本與實際資料互相獨立：門市、價格、場次及庫存永遠由MCP即時查詢。這是可下載的本機Plugin，並非已刊登到公開Plugin目錄。
