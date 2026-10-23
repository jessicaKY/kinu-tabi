# 正式後端來源紀錄點

本目錄以 2026-10-24 正式 API 容器來源為基準。app/、migrations/、requirements.txt 及 alembic.ini 共 64 個檔案已逐一比對正式容器 SHA-256，證據見 ../releases/production-2026-10-24/backend-live.json。

API、payment-reconcile、lifecycle-worker 使用相同正式 image。AI 與 hold-expiry 使用較早 image；版本及回復說明見該 release README，這兩個舊 image 的完整來源差異尚未納入，不保證以本目錄重建能重現其行為。

Dockerfile、Compose 範本、測試、seed/catalog JSON 是既有本機支援資料，未宣稱與雲端私密設定相同。deploy/aws/global-bundle.pem 是公開 RDS CA 憑證，不是私鑰。

本機開發需 Python、requirements.txt 與獨立 PostgreSQL，以及自行提供的 .env。使用 alembic upgrade head 僅初始化開發資料庫；不可將測試 seed 匯入正式資料庫。既有產品素材、會員上傳檔、資料庫、.env、私鑰及依賴目錄均不在本紀錄點。正式回復優先使用已保留的 immutable Docker image，須遵守共享發布鎖與主機 guard。

本次為後端首次補齊來源版控，不代表已重建歷史後端提交。未發布的庫存改版不包含於此版本。
