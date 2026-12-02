# GitHub 免費前端發布

發布流程由公開來源庫的 GitHub Actions 執行，前端成品存放於專用私有封存庫。發布時不需要個人 Mac 開機。Mac 原發布套件保留在 `tools/mac-cd-backup`，不安裝、不啟用。

## 日常前端更新：只確認正式上線一次

開發者／助手完成一批已核准修改後，先在同一 `cd/state` 狀態登記
`frontendAutoPreparation.request = {sourceCommit, routes, summary}`，刷新原有一小時內額度證據，
再把相同 SHA 推至 `ci/independent-services-20261030`。這是提交候選的機器資料，不是額外的本人手動關卡。
只有指定候選的本庫 push CI 第一次全部成功，才自動觸發「前端自動準備」。未指定、其他版本或非本人來源不發布。

自動流程只執行受信任 main 的程式：核對 CI／額度／分支／前端差異 → 同一共用鎖 → main 快轉 →
等待既有 Vercel Production 建置 → 核對並封存同一成品 → 顯示修改摘要、路徑與固定核對碼。
正式網域仍維持原部署，不呼叫提升、不部署 MCP 或 workers。建置錯誤、等待逾時、封存回應不明均保留鎖，不能重跑。
發布控制檔或其他服務變更須另審查；首次安裝在同版 CI 通過且 main 啟用後，可由助手用相同 CI 編號執行一次啟用接續，免重跑 CI。

使用者只需在「前端發布」選「正式上線」，填本批核對碼並勾選確認、按 Run workflow 一次。
同一成品提升後自動精簡驗收並完成登記。準備與額度有時效，過期由助手讀回狀態與額度後處理，不能偽造刷新時間。
未改功能沿用證據。最終本人驗收只確認此次修改結果，與技術驗收分開記錄。

原「登記新版本」「準備上線」保留供明確查核後的維護／復原使用，不是日常必按步驟。
「檢查新版本登記」只讀回已請求的 main 更新；「檢查上線結果」只處理原提升，不重送。
「取消尚未上線的準備」只在確認尚無提升時釋放該批鎖，不回退 main、不刪除部署。
等待本人上線期間共用鎖仍保留，不自動過期或讓下一版取代本批。

## 額度、權限與入口

- 最後正式上線只接受網站擁有者在 main 手動觸發；自動準備僅接受指定分支成功 CI 的 workflow_run，或啟用時以同版 CI 接續。不接受 PR／fork／排程直接上線。GitHub 的手動按鈕不是不可繞過的獨立審批，管理者仍可修改程式或直接使用平台。
- `VERCEL_TOKEN` 是 kinu-tabi 專案範圍；`VERCEL_AUTOMATION_BYPASS_SECRET` 供讀取受保護部署。只有發布步驟取得這兩個 GitHub Secrets；不印出、不中繼保存憑證。
- 來源庫的 GitHub `contents:write` 用於固定發布狀態與 main 快轉。跨庫成品 Release 由 `FRONTEND_ARCHIVE_TOKEN` 存取，其 Contents 讀寫權限僅授予專用封存庫；不刪除或覆寫封存。狀態以舊 blob SHA 作條件更新。同時保留 workflow concurrency；取消 runner 不會清除持久鎖。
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

完整前端成品保存到 `jessicaKY/kinu-tabi-release-archive` 的私有 GitHub Release，標籤固定為 `cd-frontend-<準備工作編號>-1`，資產名稱包含 ZIP SHA256。標籤固定在封存庫的初始提交，來源庫的產品 SHA 與成品清單 SHA-256 則寫入 Release 說明並在兩次核對時比對。準備時先確認庫仍是私人庫，再上傳一次並獨立下載，核對 ZIP、manifest 與每一檔案。準備與正式上線之間再比對 Release、資產及雜湊識別；不接受被替換的封存。送出後回應不明時保留鎖查核，不自動重送建立或上傳。

大型成品暫存於 runner 的獨立私有目錄，不放入 `cd-output`；Actions artifact 只留小型執行收據，保留 30 天並預留 10 MB。GitHub Free 的 500 MB 是帳戶適用的計費儲存額度，不能只憑本庫 artifacts 大小判定全帳戶用量；80%操作門檻保持。Release 採另一種儲存規則，不把搬移說成已刪除舊 Actions 成品。

Release 管理者仍能移除資產，固定雜湊提供完整性核對，不代表永久不可刪。前版部署、原始碼及資料／秘密備份仍須分開保留；不能承諾任意歷史資料還原。未改後端、MCP、workers 沿用現有來源/功能證據，本前端流程不會部署它們。

啟用前：先保存舊發布鎖與狀態，確認雲端狀態一致，再讓本機 `github-authority.json` 停用舊發布指令，最後啟用遠端狀態和 `FRONTEND_CD_ENABLED`。任何一半失敗就保留鎖停止；不得讓 Mac 與 GitHub 同時發布。

## 單批儲存上限例外

一般門檻仍為預留1GB後低於10GB方案的80%。本人明確核准本批9GB時，唯一cd/state可保存`oneTimeStorageAllowance`：固定完整sourceCommit、maxTotalGB=9、approvedAt/expiresAt（最多24小時）、approvedBy=jessicaKY及approvalQuote原話。實際方案仍10GB、用量仍據實記錄；只有相符版本可在含1GB預留總量不超過9GB時通過。流量、運算、Actions儲存與noPaidOverage限制不變。

來源登記、自動等待、準備與正式上線都核對版本及期限。例外寫入本批固定票據，準備後不可悄悄替換；成功complete後從active設定移除並保留在歷史票據，下一批自動回到80%。既有鎖、CI、封存、本人最後Run及權威complete不變。首次安裝控制修改須獨立審查並依既有controller升級流程持鎖快轉同一成功CI版本；日常前端自動準備仍不接受控制檔差異。
