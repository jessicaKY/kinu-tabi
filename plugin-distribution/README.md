# KINU TABI 小幫手 2.0.0

1. 解壓縮，使用Codex開啟kinu-tabi-codex資料夾。
2. 將官網AI小幫手頁的「複製安裝指令」貼進Codex，讓它設定公開選款連線；保留其他設定。第一次依提示信任此專案。看圖選款不需要會員token。
3. 設定完成後完全關閉再開啟Codex，建立新對話，說「我想預約和服體驗」。小幫手先介紹全部門市與方案，接著依六步詢問。
4. 第3步開啟小幫手提供的專用選款頁，替每位旅客選款、女生可換腰帶。按「確認搭配並送回原對話」後，等待中的原對話會接續，不用複製貼上或再傳訊息。
5. 完成攝影、聯絡資料及摘要確認後，回官網核對資料、取得正式報價並自行付款。選款與草稿都不保留庫存或名額。

本套件保留原Plugin與會員連線。需要會員專屬功能時，先在官網右側管理本人token，再將mcp.json內REPLACE_WITH_YOUR_PRIVATE_TOKEN換成本人token，保留Bearer和空格。只存於本機，不貼進對話、截圖或分享已設定資料夾。原會員API、六步、JST日期／同日時段、12個月窗口與庫存檢查不變；每次AI生成仍需獨立明確確認。

若需安裝Plugin，可在本資料夾執行codex plugin marketplace add .，再執行codex plugin add kinu-tabi@kinu-tabi-local。這是同一個KINU TABI Plugin的2.0.0版本，不是kinu_tabi_preview測試連線。設定或版本更新後重開Codex及新對話載入。

安裝用指令（可整段交給Codex執行）：
請保留所有既有設定，將公開MCP「kinu-tabi-catalog」新增或更新為Streamable HTTP，網址https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/catalog/mcp，startup_timeout_sec=25、tool_timeout_sec=70。確認服務回報2.0.0。不要把會員憑證貼入對話；完成後提醒我重開Codex建立新對話，並依本資料夾AGENTS.md接續六步。
