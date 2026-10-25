# KINU TABI 2.0.0-rc.1（獨立測試）

正式服務、原下載ZIP與本機原KINU TABI Plugin維持1.3.5。2.0.0尚未發布。此服務僅讀公開目錄、場次與庫存，建立短期選款工作階段，不建立預約／保留／報價，不接收會員token。

## 使用

MCP Streamable HTTP：`https://kinu-tabi-picker-preview-231806797310.asia-east1.run.app/mcp`（相容`/catalog/mcp`）。健康檢查`/health`明確回傳測試版和正式版號。Plugin套件位於`artifacts/kinu-tabi-preview-2.0.0-rc.1.zip`。

一般MCP客戶端：start_outfit_selection → 開啟page_url → 同輪wait_for_outfit_selection → 使用者按確認 → completed後續問剩餘六步。不要讓使用者複製或再送一次。內嵌MCP Apps取決於宿主支援，不能承諾任何客戶端都有iframe。等待工具最長50秒，pending時繼續同一輪等待；工作階段30分鐘到期。單實例記憶體工作階段，服務重啟會失效，從原對話重新開啟；不會建立或遺失正式預約。Cloud Run設定max-instances=1避免跨實例狀態不一致。

原六步不變；完整JST日期／已選同日時段、12個曆月開放範圍、全員場次和逐人合計庫存均保留。第6步僅顯示測試摘要，正式切換要使用者完整測試後另行批准。

## 重現

在專案根目錄以`docker build -f mcp-preview/Dockerfile .`建立同一份容器。基底鎖定已確認的1.3.5服務image digest，不升級依賴。設定KINU_PICKER_PUBLIC_ORIGIN為獨立HTTPS網址，MCP_ALLOWED_HOSTS包含該host與localhost:*、127.0.0.1:*。PORT=8001，啟動`python /app/mcp-preview/preview_server.py`。

本機可用既有backend虛擬環境設定PYTHONPATH=backend:mcp-preview啟動stdio_proxy.py；不應在使用者操作既有58736時重啟服務，重啟會讓其尚未送出的工作階段失效。正式來源及本機原Plugin不變。
