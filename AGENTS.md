# KINU TABI 移轉來源規則

修改前必讀 server/MAINTENANCE.md、server/MIGRATION.md、server/release.json。server/source-manifest.json 是各正式服務來源封存；backend/ 是開發來源，兩者不得未核對就互換。

這個分支不授權自動部署、切換DNS、付款、AI生成、寄信或刪資料。正式工作由共用發布協調者依原AGENTS、MULTI_THREAD_RELEASE、DEPLOYMENT_LIFECYCLE及task registry執行；新電腦必須先取得目前共用狀態與鎖，不得複製舊狀態自行發布。每次正式發布都必須同步移轉資料與來源版本，未完成時明確標示缺口。
