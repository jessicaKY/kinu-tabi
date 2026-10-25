# 版本與1.3.5回復方式

|位置|目前要求|
|---|---|
|正式MCP／官網下載／本機原Plugin|使用者完成測試後已授權升級2.0.0；以正式發布紀錄為準|
|獨立測試服務、獨立測試套件|2.0.0-rc.1|
|1.3.5回復點|原服務設定、不可變image、原下載ZIP、本機安裝及來源私人備份保持|

Git標籤backup/plugin-1.3.5-20261025保存全專案可分發來源與原ZIP；v2.0.0-rc.1保存初始候選，deploy/2.0.0-rc.1鎖定實際部署來源。backend首次納入同一Git來源，私人.env、會員token、使用者資料、登入設定及操作備份不推送。原服務的精確可執行回復點是release/baselines/plugin-1.3.5.json內鎖定的image digest及Cloud Run revision；不能拿新版重新建置聲稱是原版。

私人備份目錄：`/Users/jessicalin/codex/week19/backups/mcp-1.3.5-rollback-20261025`，權限700，檔案600。含已安裝Plugin、原marketplace來源、下載ZIP、原Codex設定及正式服務設定；雜湊在private-backup-manifest.json。此目錄不能加入Git或分享。

回復工具需要Python3.12以上（可使用既有backend的.venv-try-on/bin/python）。先執行`python3 release/rollback_mcp.py verify --private-backup <私人目錄>`。預設僅驗證，不更動。回復明確授權後才加--execute；原版現在已是1.3.5，無須為演練再改一次正式服務。

- 服務：先依ops/MULTI_THREAD_RELEASE.md取鎖並mark-started；核對目前實際revision及guard。執行restore-service，傳入--private-backup、--coordination-dir、--owner、--expected-current-revision及--execute。完整還原既有服務設定與immutable image，流量100%回到catalog134；驗公開圖片工具、受保護會員API及日期／庫存既有證據。流量切換不是瞬時，通過實際查詢才算回復。
- 下載：restore-download --download-destination <明確目的檔> --execute。逐位元還原原ZIP；正式網站變更仍需共用發布鎖及同版四入口檢查，不能只改本機就宣稱上線。
- 本機：restore-local --private-backup <私人目錄> --installed-dir <原1.3.5快取目錄> --marketplace-dir <原kinu-tabi-codex目錄> --config-file <目前Codex設定> --execute。保留目前目錄的before-rollback副本，再用官方codex plugin add重新啟用。只回復KINU相關設定、移除測試MCP，其他設定保留。重新開啟Codex／新對話刷新工具；舊對話快取不能保證立刻變更。

演練範圍須如實記錄：下載及已安裝檔案在暫存目錄解壓、逐檔SHA比對，設定合併在暫存資料測試；原線上1.3.5已在前次實際回復驗證。本次不為演練切換正式服務、不覆寫原Plugin。恢復速度取決於CloudRun流量切換及客戶端重新載入，不承諾固定秒數。

2026-10-25使用者明確表示「測試完成……完成操作步驟之後可以發佈正式2.0.0」。本批僅於AI小幫手簡明說明、套件及必要版本／端點檢查完成後正式發布。回復仍使用1.3.5原始凍結成品，不覆寫新功能或其他頁面。
