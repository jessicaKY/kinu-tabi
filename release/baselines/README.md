# KINU TABI 1.3.5 回復基準

此基準保留正式前端與Plugin來源、可重建後端程式、原公開1.3.5下載包，以及正式MCP不可變image digest。
正式前端與其他業務功能/排版未變；後端原本不在Git，本次補入來源快照。實際MCP服務精確還原以plugin-1.3.5.json指定的不可變image為準，不從候選程式重新建置。

- Plugin正式版本：1.3.5，以plugins/kinu-tabi/.codex-plugin/plugin.json為準。
- 固定下載包：files/kinu-tabi-plugin-1.3.5.zip；SHA256見plugin-1.3.5.json。
- 服務：kinu-tabi-mcp-test-catalog134，100%既有正式流量；image digest見同一manifest。
- 本機安裝版：完整私密備份留在本機backups/mcp-1.3.5-rollback-20261025，未上傳；已解壓並逐一比對30檔。
- 個人MCP token、私密設定、會員資料與上傳照片、虛擬環境、現場操作紀錄未加入Git。

回滾須遵守共用發布鎖及當批來源guard；服務切回不能代替下載套件與本機設定的核對。
此Git備份不是正式發布，也不是消費者所有已下載套件的遠端降版機制。
