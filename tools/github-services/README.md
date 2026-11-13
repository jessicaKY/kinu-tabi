# 固定版本的服務發布

此版本把同一個 GitHub 共用發布鎖接到 AWS 固定 SSM 命令與 Google Cloud Run。上線狀態以 `cd/state:release-state/frontend.json` 及該批 `service-records` 為準；程式存在、離線測試通過或 CI 綠燈，均不代表已部署成功。

本批順序固定：四個 worker 首次安裝停止接新工作機制 → MCP 建立 0% 流量候選並查健康 → 同一 MCP 成品切流量 → worker 恢復 → 一次精簡入口驗收 → 原子保存紀錄並釋放鎖。API 與前端業務程式未改，沿用目前成品；只做必要版本及健康查核。這是固定版本的首次接管，不是可填任意腳本或映像的發布工具。

## 操作

1. 本批所有控制檔經審查、同一 SHA 通過一次 Independent CI，才可快轉 main。主機安裝證據、前後版映像封存與隔離載入證據必須已存在。映像上傳與主機安裝由另行核准的固定準備批次完成，不由未審查輸入觸發。
2. Actions → `KINU AWS service release` → `準備整套發布`。輸入同 SHA 的 CI 編號、實際查得的一小時內額度與容量。此步只核對與保存計畫，不交換雲端身分或部署。成功輸出 `ticket`，有效一小時。
3. 本人核對本批版本與影響後，選 `執行已核准批次`、填同一 `ticket` 與新鮮額度、勾選確認並送出一次。只有 main、指定擁有者、手動事件及第一次執行能通過。
4. 成功必須看到 `completed: true`、`verificationVersion: 2`、同一 ticket 的保存紀錄與 `active: null`。`humanAcceptanceConfirmed: false` 表示工具完成，不能代替本人驗收。

額度欄位來自操作者實際讀回，不宣稱是平台強制消費上限。AWS/GCP 身分短期保留於記憶體；GitHub 記錄不包含憑證、完整環境設定、會員資料或照片。

## 驗收與失敗

正式官網完整核對固定前端檔案、`/looks` 與 API；Vercel 備用網址只核對認證平台別名同部署；AWS 僅一筆保留路徑與參數的 307 及直接 API 健康；5173 固定轉址沿用既有證據。備用網址不宣稱 HTTP/TLS 本次實測，單筆轉址不代表所有路由。未改預約、付款、退款及 AI 功能不重測。

SSM 每個固定命令上限 900 秒，整個 Actions 工作上限 25 分鐘。首次 worker 替換期間四個背景角色暫停，工作可能延後；不承諾零中斷。只有已確認原程序完全沒變、且尚未開始替換的前置檢查失敗，才可解除本批剛加上的凍結。開始替換後失敗不自動恢復或重送，保留共同鎖與主機交易紀錄，先釐清外部付款／生成／寄信結果。

已知操作可選 `查核既有批次`，只查原操作編號，不再送部署。期限過後或 recoveryRequired 時僅讀結果，不清鎖。遺失 SendCommand 回應、未知工作結果及部分替換，均需審查實際狀態後另擬恢復；未提供自動資料庫還原、強制解鎖或自動程式回滾。

## 後續服務版本

後續改動仍須產出新的固定服務清單、來源、成品與相容性計畫。首次安裝計畫不能對已裝 fence 的 worker 重跑；既有 `aws-preparation/host_executor.py` 是保留的 image-only 準備實作，仍未啟用，不能拿來繞過共用鎖或當成常態 API 發布已驗收。API 本批未改，不為展示而重新部署。需要 API 來源端維護或另一種 worker 更新時，須先備妥對應的安全更新計畫與實際接線，再執行該次版本，不得宣稱本批涵蓋所有未來更新。

## API CD（2026-11-13）

本批 `releaseType=api` 沿用 `services-cd.yml`、`cd/state` 共用鎖、既有 OIDC 與固定 SSM v2；不另開入口。準備階段須核對同一 SHA 的 CI、兩份可下載封存、已安裝 executor、免費額度與容量。完成準備後保留同一 ticket，由本人勾選確認並執行「執行已核准批次」。準備完成不代表正式發布。

首次候選保留原 API 的全部業務 layers 及 runtime Config，只增加 `/usr/local/share/kinu/api-release.json` 來源標記，藉不同 immutable image 驗證真實替換。僅適用本批 schema 相容、映像限定更新；後續候選仍須更新基準、封存及相容性證據。本批沒有資料 migration；原有啟動流程會照常執行。

API 為單機短暫維護。固定 Uvicorn PID1 收到 SIGTERM 後停止接受新連線、等待在途請求；`docker stop --time -1` 不強制殺除。客戶端等待逾時、回應遺失或主機基準改變均保留同一操作與鎖，不自動重送或重新準備。確認正常結束和 shutdown 日誌後才替換映像，保留原實際環境、掛載與 compose 設定，四個 worker 不重啟。健康、映像、來源標記、設定或 worker 身分不符均不能 complete。

驗收採 verificationVersion=2：正式站全檔與 API、Vercel 別名指向、AWS 單筆保留路徑參數的 307 與直接 API；5173 沿用既有固定轉址證據，未改業務沿用既有驗收。只有本批操作及必要入口核對通過才更新 serviceVersions.api/backendImage 並釋放鎖。

復原依據：前一 API immutable image 已獨立封存，原 compose 鏈與實際私密環境保留在主機交易資料；executor 安裝保存前一 loader/activation。失敗只查核同一 SSM command/交易日誌，先確認是否已停止或替換，再由既有共用鎖下的限定復原處理；本批不自動回滾、還原資料庫或刪除部署。


## 常態 worker 與獨立 MCP 候選（2026-11-13）

同一 `services-cd.yml` 入口支援準備目標 workers 或 mcp；正式執行／查核由已保存票據決定服務，不因表單預設值切換範圍。API 既有模式保留。`releaseType=selectable` 的受審查設定可同時保存兩個限定候選；任何映像、來源、主機／Cloud Run 設定基準或封存更動須鎖定新候選並取得同版 CI。準備階段不交換雲端身分或部署；最後本人核取及 Run workflow 保留。

worker 常態更新只接受已裝 FileFence 的 1–4 個指定服務：保留既有歷史、停止接新工作、等待 active=0 與 uncertain=0，讀取外部未決工作統計，才停止原容器、切換 fence image、以固定映像重建。全部候選仍停工時先核對來源／設定／API 與未選服務，再恢復接單。任一步異常均保留同一鎖及 journal，不清空 active/uncertain、不自動回滾或重送。既有首次 bootstrap 不得重跑。

MCP 獨立流程只有 stage → 無副作用探測 → promote，不要求 worker bootstrap/resume，也不發送 AWS 指令。保留固定映像 digest、原設定與原流量回復依據。

新模式驗收的前端 manifest 從當批 publishedBefore/plan.baselineSha256 綁定的 cloudEvidence 取得，以不可變 cd/state commit、固定 records/<hash>/manifest.json 路徑及 SHA256 核對，避免硬編碼舊前端版本。入口仍採 version2 的實測／平台別名／沿用證據分層。

目前這是候選能力，實際啟用／發布／本人驗收以 KT-WORKERS-CD-20261113 與 KT-CICD-REMAINDER-20261113 證據為準；不得把本節當成已發布。
