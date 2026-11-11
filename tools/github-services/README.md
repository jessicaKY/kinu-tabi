# 服務身分查核（第四步的一部分）

這份流程只確認 GitHub 能取得 Google 短期身分，並讀取現有 MCP 版本與映像庫。沒有部署、切流量、上傳映像、建立付費資源的操作。GCP-CD-01 已於 2026-11-12 設定並逐項讀回；不代表完整後端 CD 已完成。

目前保存於不部署的 `cd/services-identity-20261112` 候選分支，尚未放到 main，也沒有執行 GitHub 身分交換。因 main 推送會觸發 Vercel 建置，本次「不要部署」期間不推 main。啟用時須先審閱 controller 改動、通過同一 SHA 的既有 CI、查額度，再持共同鎖按既有 main 快轉規則整合；不能走一般產品更新來繞過 controller 審查。

## 之後怎麼查

1. 合法啟用後，先由操作者執行 `ops/cicd-plan/compute_monitor.py --before-actions`，未知就停。這個檔案在協調工作區，不在此 Git 分支。
2. GitHub Actions →「服務身分查核」→ Run workflow，選 main。「只查身分，不部署」是唯一操作。
3. 輸入這次的額度 JSON：`checkedAt` 為實際觀測 Unix 秒數、`computeUsedUSD` 為當期用量、`computeLimitUSD` 為已確認的 12、`noPaidOverage` 為 true。不能複用舊觀測，程式拒絕超過一小時或接近 80% 的資料。這是操作查核，不宣稱能防管理員輸入錯誤數字。
4. 本人勾選並按 Run workflow。成功結果保存在同一 `cd/state:release-state/frontend.json` 的 `serviceIdentityChecks`；只記必要結果，無憑證或完整環境內容，不另建 Actions 成品。

短期 token 只留記憶體，要求 600 秒。只讀指定 Cloud Run 與 Artifact Registry metadata，沒有列 secret／讀環境變數值。Google IAM 信任仍限制 owner ID、repository ID、main、指定 workflow、手動事件與本人 actor ID；沿用 GitHub Free 的限制，這不是管理員無法修改的強制審批。

## 失敗怎麼處理

查核與前端共用 `kinu-single-publication` concurrency、同一個 `cd/state` 條件寫入鎖。不另開發布鎖。任何讀取失敗、版本差異或寫入回應不明都停止並保留鎖；不能直接重跑／強制解除。由協調者先查同一 run 結果及遠端狀態，確認該鎖為 `service-identity-check`、本流程僅執行讀取、沒有其他持有者或後續寫入，再依共用恢復規則處理。此候選未提供任意解鎖功能。

本地測試會注入假資料，不會接觸雲端：`python3 -B -m unittest discover -s tools/github-services -p 'test_*.py' -v`。它們覆蓋身分、額度、共用鎖、讀取失敗、版本／流量變動及憑證錯誤不輸出。不是 GitHub 真實交換成功證據。

## 第四步仍缺

- GitHub 真實短期身分交換與讀取驗收（目前禁止部署，未整合 main）。
- MCP 發布／失敗處理與回復流程，以及新映像的交付方式。現有 registry 權限只有 reader，不能上傳新映像。
- AWS 限定發布身分、固定 SSM document／主機執行器及映像離機復原。目前都沒有套用；AWS 權限須另列具體範圍核准。
- 首次服務發布與入口必要驗收，須等使用者允許部署，再選具體版本。未重跑付款、AI 或其他未改業務功能。

官方介面依據（2026-11-12查閱）：[STS](https://docs.cloud.google.com/iam/docs/reference/sts/rest/v1/TopLevel/token)、[短期權杖](https://docs.cloud.google.com/iam/docs/reference/credentials/rest/v1/projects.serviceAccounts/generateAccessToken)、[Cloud Run 讀取](https://docs.cloud.google.com/run/docs/reference/rest/v2/projects.locations.services/get)。Cloud Run v2 回傳格式另用現有管理登入實際唯讀核對；這不算 publisher 身分測試。
