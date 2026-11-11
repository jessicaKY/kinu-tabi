# 多對話串共用發布流程

實際最新基準以`../.kinu-release/published.json`為準，不以任一對話最後訊息為準。

## GitHub 免費發布切換（2026-11-12，啟用旗標存在時優先）

只有 `.kinu-release/github-authority.json` 存在時，本節取代下方的本機發布指令：先執行 `python3 ops/task_registry.py list` 或 `python3 ops/release_guard.py status`，由固定私人庫 `jessicaKY/kinu-tabi` 的 `cd/state:release-state/frontend.json` 更新本機快照。遠端讀取失敗就停止，不沿用舊 published 版本。

- 日常前端發布使用 GitHub Actions「前端發布」。`cd/state` 條件寫入與 Actions concurrency 為同一個操作鎖；舊 active 鎖保留作切換證據，已停用本機 acquire/mark-started/complete/release，不能刪旗標另開發布入口。原 Mac 套件僅保存、不啟用。遠端 active 或 recoveryRequired 未解除時不得開新批次。
- main 仍僅快轉到通過既有 CI 的同一 SHA；推送後只建立 Production 待上線成品。Vercel 自動指派須關閉。GitHub 先準備、保存完整成品，再由使用者手動觸發正式上線；同一部署不重建。新來源推送前亦須取得唯一協調鎖，禁止在已準備批次中改 main。
- 正式發布驗收包含兩個正式網域、AWS 307/API 的全檔與路由/健康檢查；固定 5173 轉址沒有變更時可沿用明列 hash 的既有證據，不把雲端 runner 的 localhost 當使用者 Mac。本次首次轉換仍另做本機四入口驗收。未改業務功能不重測。
- 發布請求先保存再送出一次；回應遺失保留鎖，只查上線結果。全部通過後雲端 complete 原子更新遠端 published；本機 guard complete 不再是另一個權威。手動 Run workflow 是免費方案的操作確認，不是管理者無法繞過的審批。
- 每次使用 Actions 或建置前保留原額度規則；未知就停，不新增付費資源。首次只開放指定驗證 SHA，不能把候選、CI 成功或秘密名稱已保存說成第三步驗收完成。
- 後端、MCP、workers 尚未納入這個前端工作流程。第四步完成共同鎖接線前，不可利用舊本機指令另行發布它們。

操作與限制：`kinu-tabi-release/tools/github-cd/README.md`；實際切換和驗收證據：`ops/task-notes/KT-CD-GITHUB-20261111.md`。旗標不存在時仍沿用原流程。

## 容量、部署清理與歷史復原

發布與清理前讀 `DEPLOYMENT_LIFECYCLE.md`。每批紀錄容量、成品／建置次數、封存狀態與回復對應，不增加重複建置或未改功能重測。部署移除前展示風險與確認表，移除後提醒使用者依固定項次驗收；使用者核取不得由工具結果代勾。核取規則與模板見該文件及 `checklists/deployment-cleanup-20261026.md`。容量門檻為專案操作規則，尚非已上線自動guard；雲端保留期限、告警與自動清理未因文件更新而啟用。

## 跨串通知方式（2026-10-24 起）

遵守 `../AGENTS.md`「跨串通知精簡」：完整內容只維護在共用檔案；在既有使用者授權內，依任務範圍、依賴及發布責任，只向本次實際受影響且需要採取行動的串發送一次一行通知。同批更新合併，不群發全文、不重送相同內容、不要求逐串回覆收到。閒置或未受影響串於下次工作讀取最新共用規則；必要交接仍保留。

通知範例：`發布規則已更新：請讀 ops/MULTI_THREAD_RELEASE.md「單一前端來源」，依最新規則接續本串任務；無須回覆收到。`

收件串直接依規則工作；衝突、阻塞、失敗、必要交付與使用者決策仍照實回報，證據留在原任務note／登記。本次調整不變更同步與發布功能，不免除發布鎖、mark-started、四入口必要檢查、guard complete或回復要求；安靜接收不代表已完成交付或發布。

## 單一前端來源（2026-10-24起，取代舊副本同步）

正式前端唯一成品在Vercel；www.jessicakylin.com與kinu-tabi.vercel.app共用部署。AWS IP非API及5173以307保留路徑與查詢參數導向正式網域，網址列會變正式網域，登入使用正式網域同一來源。AWS /api/不轉址、不改CORS／上傳／API容器。舊靜態檔與preview備份只作回復，不繼續更新或自動啟用。5173轉接器只須啟動一次，後續發版不重啟。

## 四步加速流程（預設）

發布時保留全站動態路由共用恢復與HTML重新驗證快取設定；`npm run build`內的`routeModule.test.ts`須通過，避免新增頁面漏保護。載入機制本身修改才按路由清單做停用快取的逐頁載入及舊chunk失效恢復驗證，其他小修沿用既有證據，不重跑業務功能。詳見AGENTS.md「網站更新與舊分頁載入保護」。

1. 完成核准範圍，只確認本次實際改動；既有功能證據沿用。最終commit、影響路由與證據只交付一次，不等待無關工作。
2. 同一發布者整合最終commit、取得鎖；檢查有無相同commit及建置輸入的可用成品，有則沿用，否則建置一次。Preview與正式優先沿用可提升部署；若平台實際另建，記錄次數與原因，避免額外本機建置。
3. mark-started後只提升Vercel正式部署，固定正式成品與manifest；兩正式網址共用部署，AWS非API及5173自動轉接。禁止再複製AWS前端或切換5173成品。後端有變更才另以同鎖部署API，未改則沿用。
4. 用下列工具一次平行檢查四入口全檔雜湊、相關路由與API健康，正式站代表畫面沿用當次owner有效證據；成功後guard complete並交付。失敗保留紀錄，只修復／重做失敗範圍，最終報告須涵蓋同一候選的四入口成功結果。

```sh
python3 kinu-tabi-backend/tools/verify_four_frontend_entries.py --release <本批KT-ID> --route /<受影響路由> --report <本批報告.json>
```

可重複指定`--route`；`/looks`必查。預設全域最多8個同時GET，未減少全檔檢查；`--schema`須符合本批後端版本（預設0019_image_edits）。報告保留release_guard需要的欄位，另記耗時與每項失敗；不付款、不生圖、不建立入口。部署等待採事件或有界等待，不反覆讀取同一狀態。以任務note記修改／建置／同步／檢查耗時與失敗原因，不另加人工等待關卡。

禁止逐檔／逐站等待。工具先排入全批請求，以as_completed收集，哪項先完成就立即輸出一行checked事件，空位繼續下一項；個別檔案等候或失敗時其他檔案照常執行。每個請求30秒逾時，報告最後統整全部成功／失敗；只有全部必要項目成功才passed。

以下為上述四步的必要鎖與恢復細節，不是額外重跑一輪流程。

## 小修優先流程

依 AGENTS.md「小修執行流程」：**只改核准範圍、不擅自改版面結構 → 一次修完整 → 受影響範圍最小確認 → 同一發布者一次發布 → 正式生效並完成四入口必要部署檢查才算完成**。不發布已知不完整的中間版，不讓 ready 小修等待無關工作；未改功能沿用證據、不重測。既有 started 批次、鎖、失敗與恢復規則仍適用，不因時限跳過或繞過。交付時須寫明核准範圍、唯一最終候選與沿用證據，減少重複交接、建置及驗證。

1. 每串先讀共用狀態，以該Git commit開獨立feature branch／worktree；只做使用者核准的範圍。交付差異、測試及原base，不能各自修改線上入口。已在進行的舊串也須先重新讀取共用狀態。
2. 一位發布協調者在正式來源整合核准commit，解決衝突、建置並核對候選版本。工作樹須乾淨，候選必須包含已發布版本歷史。原開發副本與備份保留；新的來源尚未驗收不能覆蓋已發布成品。
3. 使用共用鎖，例如：`python3 ops/release_guard.py acquire --owner <目前對話ID> --candidate <完整候選SHA>`。其他串仍可在各自分支工作，但不能發布。中斷後不會自動把鎖讓給另一串。
4. 同一來源出Preview並沿用可提升部署。變更正式入口／AWS／5173前先執行`release_guard.py mark-started --owner <對話ID> --ci-run <成功 run ID>`。只提升Vercel一次，封存正式成品與manifest；AWS非API與5173自動導向該正式來源，不再上傳或複製前端。舊`assemble_frontend_sync.py`及`use_approved_local_preview.py`在shared-canonical狀態會拒絕操作，避免舊串恢復多份副本。
5. 跑四入口必要的成品版本／雜湊、路由及API健康檢查。依AGENTS.md「驗證範圍與既有證據沿用」，已在沙盒通過且邏輯未變的功能沿用證據；純位置調整及新增同功能按鈕跳過功能重測。只有修改功能邏輯或出現新問題才驗受影響範圍。修正失敗必須保留失敗紀錄；尚未全通過時，向使用者明確回報哪些入口已發布、哪些未完成。
6. 完成後：`python3 ops/release_guard.py complete --owner <對話ID> --report <四入口報告JSON> --manifest <成品manifestJSON>`。工具拒絕其他owner、不同commit、缺入口、雜湊未全通過或早於本次鎖的舊報告。更新`.kinu-release/published.json`後釋放鎖，再保存部署ID、回滾點、影響與限制。

放棄尚未完成的批次時，核對雲端實際狀態並執行`release_guard.py release --owner <持有者>`；這不會回滾網站。已標記開始但未完成的批次會留下`recoveryRequired`，下一位正常acquire會被拒絕。協調者核對線上狀態、決定收斂或回復後，才用`acquire ... --recovery`接手，通過新驗收並complete後清除此旗標；不得自動忽略旗標。

這是專案規則及本機協調防護，**不是Vercel／AWS帳號層的權限隔離或已建好的全自動CI/CD**。它不能阻止有人繞過流程直接操作控制台；也不會自動合併語意衝突。因此其他維護者與所有對話串都須遵守`../AGENTS.md`。目前沒有新增雲端憑證、排程或自動發布作業。

後端目前未納入前端Git來源；其雲端變更同樣要排隊取得鎖，附後端獨立版本與驗收。先前的資料庫與AI證據不表示最新前端發布也重新執行了那些會寫入／付費的流程。

## 任務與設計交付清單
發布紀錄列出納入的任務ID、owner對話串ID、共同基準與整合commit；先讀TASK_LEDGER.md的活躍/ready任務，再依DESIGN_REVIEW.md核對核准設計。驗收限本批實際變更範圍，已通過且未改動的功能沿用證據；純位置或同功能按鈕不重跑功能。新改動功能才需相應驗收，不能用檔案hash或固定/looks代替。未納入的任務保持待整合，不誤標已發布。工具鎖的實際檢查、沿用證據與本次人工/瀏覽器驗收分開記載。

## main 正式發布、CI 與前端回滾（2026-11-03）

1. 在 `week19` 的功能工作樹整合本批修改。於即將推送測試分支前依下方規則查額度，確認該分支沒有開啟的 PR。一次推送至 `ci/independent-services-20261030`，等待 Independent CI。若程式再變更，新 SHA 必須重新取得對應檢查。
2. 正式來源工作樹 `kinu-tabi-release` 使用 `main`。只把先前已發布版本快轉至通過測試的固定 SHA。取得共用發布鎖，核對官網、已保存的前版與容量，執行 `python3 ops/release_guard.py mark-started --owner <持鎖 owner> --ci-run <成功 run ID>`。工具唯讀查核 GitHub 儲存庫、測試分支、候選 SHA、attempt、六個 job 與總關卡。CI 失敗、缺少成功 run、SHA 不同或需要非快轉時，停止發布。
3. 正常推送完整候選 SHA 到 `refs/heads/main`。Vercel 的既有 kinu-tabi 專案只從 main 發布 Production。main push 不觸發本專案第二次 CI。原 deploy/react-20261023 分支留作歷史記錄，不再推送或同步。
4. 確認正式網址實際部署的 branch、SHA 與部署 ID，封存成品，完成四入口驗收後再執行 guard complete。保存 CI run、前版部署及回復證據。若健康異常，持鎖依回復授權切回前版；向前 revert／修正提交仍先走測試分支，再快轉 main。正式資料庫與訂單的復原另行處理。
5. 私人免費庫目前依本機協調器把關；能直接操作 GitHub 或 Vercel 的帳戶必須遵守同一程序。

### GitHub Actions 額度查核時機（2026-11-03 更正）

僅在即將執行會觸發 GitHub Actions 的操作時，由操作者在本機執行一次 `python3 -B ops/cicd-plan/compute_monitor.py --before-actions`。這包括會觸發 CI 的分支推送、PR 建立／更新、手動啟動及重跑。只在本機修改或測試、查已有 run、推送已驗證的 main 或保存不觸發 CI 的分支時，不查帳單。每小時的 github-80 排程已刪除。

讀取當期帳戶已登錄的用量；本期首次觀察到達 80% 時在對話提醒。若資料未知，先保留該次操作，等下一次要使用 Actions 時再查。單次授權、預算 US$0 及禁止付費超額條件沿用既有規則。
