# Cloud Run MCP 測試站

2026-10-23：已部署至 Google 台灣 asia-east1，後端為 AWS 台北 ap-east-2 的 FastAPI。
公開 MCP：https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/mcp 。網站：https://kinu-tabi.vercel.app 。

14 個工具包含門市、方案、款式、每日庫存、名額、本人草稿及既有試穿工具。所有 /mcp 請求仍由 FastAPI 驗會員 token；匿名及撤銷的 token 不可查詢。MCP 沒有付款、保留、取消、退款或管理員工具；本人草稿必須另外確認，之後回網站閱讀政策、報價及付款。

使用者已自行建立會員 token 並明確同意私存這台 Mac。Codex 使用本機 header helper 讀取 mode 600 私人檔案，config.toml 不含 token；原生 app-server 已實際辨識 14 個工具，不啟動模型子任務。公開 HTTPS 查詢證據見 docs/cloud-mcp-query-acceptance-2026-10-23.json。

依最新指示「先完成 MCP 查詢，暫不開雲端生成」，AWS 的 TRY_ON_ENABLED=false。Google 聯合身分方案僅有準備檔案，沒有套用權限、沒有啟動試穿 worker，也沒有執行最後一張 M1。關閉 AI 時 list_kimonos 讀有效商品目錄；開啟時才讀試穿參考素材。

服務限制：1 CPU／256 MiB，最小 0、服務及 revision 最大各 1、concurrency 20、timeout 60 秒、request-based billing、關閉 CPU boost。Runtime SA 無 Google 資料角色；build SA 僅有專用映像庫 writer 與專用 build bucket objectAdmin／legacyBucketReader。原始碼包只有四個 transport 檔案，不含照片、DB 密碼或會員 token；Host allowlist 僅允許上方完整 hostname。

最新 revision、digest、build ID 以 deployment-plan.json 為準。隔離驗收 58 項，使用合成照片和假 provider，Google 呼叫 0 次；另有 10/22 本機真實生成歷史證據，不能當成本輪雲端生圖。

費用：使用現有額度、不升級付費。US$2 是這個測試環境累計消耗的檢視門檻，不是剩餘額度、硬上限或已建立的自動監控。UI 顯示的試用額度未標幣別，不將它稱為美元。

AWS MCP 啟用設定目前保存在 /opt/kinu/runtime/app.env；既有 Secrets Manager 仍含較早的停用基準，重新初始化前必須合併設定，不能直接重套舊 bootstrap。Vercel 的 Production 標籤不代表正式 TapPay 已啟用。
