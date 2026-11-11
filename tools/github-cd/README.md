# GitHub 免費前端發布

這個流程使用既有私人庫和 GitHub 的 Ubuntu 執行器。發布時不需要個人 Mac 開機。Mac 原發布套件保留在 `tools/mac-cd-backup`，不安裝、不啟用。

## 操作

1. 在 GitHub Actions 選「前端發布」→ Run workflow，分支選 main。
2. 選「準備上線」，填入已通過 Independent CI 的完整 SHA、CI 執行編號、Vercel 待上線 Production 部署 ID；核對額度後勾選確認。
3. 等這次工作成功，記下結果的核對碼 `ticketDigest`。這次會檢查並保存實際下載成品，沒有切換正式站。
4. 另開一次 Run workflow，選「正式上線」，貼入核對碼並勾選確認。只送出一次提升，同一部署不重建。工作成功才算完成。
5. 若上線工作中斷，先讀 `cd/state` 分支的 `release-state/frontend.json`；已記錄 `promotion-requested` 時只選「檢查上線結果」，不得重送正式上線。

準備過期或檢查失敗且尚未送出提升，可選「取消尚未上線的準備」。這只釋放這批工作，不刪除部署。提升之後驗收失敗會保留紀錄和鎖，不能開下一批或自動回滾。

## 額度、權限與入口

- 只有網站擁有者在 main 手動觸發；沒有 push、PR 或排程發布。私人 GitHub Free 的手動按鈕不是不可繞過的獨立審批，管理者仍可修改程式或直接使用平台。
- `VERCEL_TOKEN` 是 kinu-tabi 專案範圍；`VERCEL_AUTOMATION_BYPASS_SECRET` 供讀取受保護部署。只有發布步驟取得這兩個 GitHub Secrets；不印出、不中繼保存憑證。
- GitHub `contents:write` 只用於固定發布狀態檔；程式以舊 blob SHA 作條件更新。同時保留 workflow concurrency；取消 runner 不會清除持久鎖。
- Vercel `autoAssignCustomDomains` 必須為 false。提升若恢復自動指派，只修回這個 false 設定並查核，其他設定保持原樣。
- `cd/*` 分支禁止 Vercel 自動部署；main 仍建置 Production，但須手動提升才接正式網域。
- 每次使用 Actions 前依共用規則查額度。`release-state/frontend.json` 的 quota 必須是最近一小時的實際觀測；在 GitHub 編輯此非機密數值也可操作，不需要 Mac。無法確認、超過內部 80% 預留門檻即停，不自動付費或清理。quota 是操作證據，不是平台帳務硬上限。
- 雲端逐檔檢查正式網域、Vercel 網域及 AWS 轉址/API。個人 Mac 5173 不可從 GitHub 存取，明列沿用既有固定 307 轉址證據，不冒稱本次實測；首次切換仍另外在本機完成四入口必要檢查。

## 初次驗證限制與保存

首次只接受 `initialValidationSource` 指定的已核准版本及既有 95 檔雜湊，未開放任意產品變更。程式、合成測試或憑證設定完成不代表已正式驗收。第一次實際發布成功後，才按任務紀錄接續一般版本的 manifest 交付流程。

成品 artifact 保留 30 天；這是此次發布證據，不是永久歷史備份。使用既有完整本機封存和前版部署作回復依據，不能承諾任意歷史資料還原。未改後端、MCP、workers 沿用現有來源/功能證據，本流程不會部署它們。

啟用前：先保存舊發布鎖與狀態，確認雲端狀態一致，再讓本機 `github-authority.json` 停用舊發布指令，最後啟用遠端狀態和 `FRONTEND_CD_ENABLED`。任何一半失敗就保留鎖停止；不得讓 Mac 與 GitHub 同時發布。
