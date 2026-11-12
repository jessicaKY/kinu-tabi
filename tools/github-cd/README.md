# GitHub 免費前端發布

這個流程使用既有私人庫和 GitHub 的 Ubuntu 執行器。發布時不需要個人 Mac 開機。Mac 原發布套件保留在 `tools/mac-cd-backup`，不安裝、不啟用。

## 操作

1. 在 GitHub Actions 選「前端發布」→ Run workflow，分支選 main。
2. 選「登記新版本」，填入已通過 Independent CI 的完整 SHA、CI 執行編號及剛核對的額度JSON，勾選確認。先取得同一個共用鎖，核對CI與發布程式未被替換，再將main快轉；Vercel只建置待上線成品。中斷只選「檢查新版本登記」，不重送main更新。
3. Vercel成品READY後選「準備上線」，填同一SHA、CI編號、部署ID與受影響路徑。從該部署取得綁定來源的完整manifest，下載核對所有檔案；不用重建。額度過期時附新JSON。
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
- 上線後只在正式官網逐檔核對完整成品、受影響路由與 API 健康。Vercel 備用網址僅核對經認證的平台別名是否指向同一部署；不另外下載前端，也不宣稱其網址經過本次HTTP實測。AWS僅檢查一筆含查詢參數的固定307轉址及直接API健康，不跟隨轉址重新下載成品。個人Mac 5173未改固定轉址時，明列沿用既有證據，不冒稱本次實測。首次切換或轉址設定修改仍須另驗受影響入口。
- 驗收報告verificationVersion=2逐入口標示full-artifact、deployment-alias、redirect-and-api；任何必要檢查失敗仍保留恢復狀態與共用鎖。這降低重複下載，不免除封存、來源CI、同一成品、別名／主機指向及API健康確認。

## 常態版本與保存

一般產品更新不再使用固定95檔或initialValidationSource。既有Vite建置結束後產生assets/kinu-release-manifest.json，包含本次來源SHA及全部實際檔案的大小與SHA256；清單自身在下載後另算hash。只讀該固定專案的受保護部署，版本不同、隱藏檔、API路徑、缺檔、變更或容量超過180MiB就停止。

只有已通過固定CI政策、從已登記main快轉、且發布工具未變更的候選能走一般流程。修改workflow或發布程式須另行審查，不能靠候選自己改測試變成綠燈。手動流程仍不是不可繞過的平台審批。

取消尚未發布的登記不回退main、不刪部署；保存stagedMain讓後續版本仍須從它快轉。正式提升後不接受取消或重送，只檢查同一批結果。驗收與manifest寫入cd/state獨立records路徑，與狀態更新同一個快轉commit保存，避免新版本沿用舊驗收路徑。

本機測試及分支程式完成不表示常態流程已正式啟用；啟用進度以KT-CD-GENERAL-WIRING-20261112任務紀錄為準。

成品 artifact 保留 30 天；這是此次發布證據，不是永久歷史備份。使用既有完整本機封存和前版部署作回復依據，不能承諾任意歷史資料還原。未改後端、MCP、workers 沿用現有來源/功能證據，本流程不會部署它們。

啟用前：先保存舊發布鎖與狀態，確認雲端狀態一致，再讓本機 `github-authority.json` 停用舊發布指令，最後啟用遠端狀態和 `FRONTEND_CD_ENABLED`。任何一半失敗就保留鎖停止；不得讓 Mac 與 GitHub 同時發布。
