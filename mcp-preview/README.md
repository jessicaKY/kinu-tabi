# KINU TABI 2.0.0

經使用者完成2.0.0-rc.1測試，2026-10-25明確授權：先更新AI小幫手簡明說明，再正式發布2.0.0。實際上線狀態以共用.kinu-release/published.json與本批發布紀錄為準。

正式公開選款MCP：https://kinu-tabi-mcp-test-231806797310.asia-east1.run.app/catalog/mcp。原會員/mcp保留原驗證及工具，未改會員、額度、照片、草稿或付款流程。公開選款不需會員token，不接收聯絡資料，不保留庫存。下載仍為原/assets/kinu-tabi-plugin.zip，Plugin名稱KINU TABI，版本2.0.0；原1.3.5備份與回復點保留。

第3步start_outfit_selection→原對話開page_url→同輪wait_for_outfit_selection→使用者選圖確認→completed後接續原六步。無需複製貼上或再送訊息。內嵌iframe取決於宿主支援；其他客戶端在專用網頁選款，仍由等待呼叫接續。工作階段30分鐘到期，服務重啟會失效，從原對話重新開啟；任何查詢都不建立預約。

production_server.py組合原1.3.5 authenticated member app與已驗收的picker routes。正式容器以Dockerfile.production建置，從已驗收RC1不可變image延伸，只換公開互動檔與版本。設定KINU_PICKER_PUBLIC_ORIGIN為正式CloudRun服務origin，保留原會員API/host/account設定及max-instances=1。每次等待50秒，客戶端tool_timeout_sec=70。

獨立RC1服務保留原image、不隨正式發布變更；重現舊版請取deploy/2.0.0-rc.1 Git標籤。重現1.3.5使用backup/plugin-1.3.5-20261025標籤及release/ROLLBACK.md。
