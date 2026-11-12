# AWS 保存、復原與發布準備包

本包是可審查、已做離線測試的準備候選，**不是可安裝上線的發布器**。2026-11-12 使用者只授權第1、2項準備；沒有部署、切流量、新權限、實際映像上傳或新增付費資源授權。`host_executor.py` 的 `PREPARATION_ONLY=True` 會在任何主機存取前停止，即使 root、config.enabled=true 或 SSM 傳入核對碼都不能啟動。不得為試跑擅自移除此閘門。

## 1. 保存與復原

已收取交接的 SSM `63c597a1-f794-40e2-82af-d4380a18de3e` 與 CloudShell 結果，沒有重送。metadata 觀測於台北 2026-11-12 04:40:57；主機盤點時間為04:39:16。這是收回既有結果，不是本串重新查主機。五服務 image ID、13份 Compose 檔 hash 與上一輪相符，也與313筆來源參照相符。完整逐服務對照位於 `output/cd-services-20261112/aws-restore-inventory.json`。

|服務|現行映像標籤後綴|保存及復原現況|必要相依與最小隔離檢查|
|---|---|---|---|
|api|KT-20261027-rental-states-v1|來源已保存；完整映像未離機、未載入演練|schema 0019、13份 Compose、私有media／retention與try-on-assets；隔離後只讀健康／契約|
|hold-expiry|KT-20261023-mcp-business-v2|同上|2份 Compose、DB／retention；啟動會改資料，只能在隔離空庫測試|
|payment-reconcile|KT-20261024-same-day-v1|同上|2份 Compose、DB與付款設定；隔離演練不得連正式付款端點|
|lifecycle-worker|KT-20261027-no-show-v1|同上|13份 Compose、DB／retention；隔離演練不得處理正式訂單或寄信|
|try-on-worker|KT-20261024-scenes-worker-v1|同上|7份 Compose、media／assets、google-wif.json與外部身分；沿用未改生成證據，不發起生成|

來源基準是私人 GitHub `server/current` 的固定 commit `3b82c778df3737f62c7cace6f5db3ea4e7790b5d`，不是本機舊 ae63597 checkout。來源與套件清單能協助重建，但不等於保存原映像；重新 build 會產生新成品，不能宣稱與原映像相同。五服務 RepoDigests 都是空；Docker image ID 是 config digest，不是 GHCR registry manifest digest。

現有 S3 `kinu-tabi-test-artifacts-gbimmvhmq9yy` 有24個 backups 物件，共103,248,427 bytes。最新配對 `kinu-test-20261111T183300Z`：dump 385,129 bytes、media 12,521,016 bytes；HEAD大小符合manifest，SSE為AES256。此輪沒有下載資料或照片，所以 manifest 提供的 SHA256 **尚未經內容重新計算驗證**。備份服務上次exit=0、timer active。S3 versioning未啟用，backups保留7日、releases保留14日；不是永久封存。journal有每日上傳紀錄，但不代表即時連續保存或已重播驗證。

`backup-host.py` 先dump、再打包media、再上傳journals；三者不是同時凍結的快照。還原前須檢查中途新增／刪除、媒體過期、孤兒檔與遺失引用，並從最新journal重播刪除。無法僅以兩個檔案同名推定交易一致。未證實RDS時間點復原、完整機器快照、跨帳戶備份、任意歷史資料可復原或可量測RTO/RPO。

### 映像保存與隔離載入準備

1. 後續取得具體執行／容量／傳輸授權後，刷新主機版本與空間；固定服務image ID，使用清單的 `savePreview.command`。此輪沒有執行docker save。盤點時剩15,022,977,024 bytes，不能當未來空間保證。五個image size總和會重複計算共用層，也不是tar實際大小或費用。
2. 在原主機受控目錄先執行 `archive_check.py` 檢查原tar，不解壓、不載入、不執行。限定單一linux/arm64映像，逐層hash與順序核對、檢查路徑、重複項目、環境欄位及內容模式。所有歷史層都看，後層刪除不會掩蓋早層敏感資料。只輸出發現類型與路徑hash，不輸出命中值。
3. 模式檢查無法證明沒有秘密。每層仍需人工審查來源／build history／embedded env；掃描結果始終保留 `sensitiveLayerReviewPassed=false`。有私人資料或秘密則停止上傳，另提加密保存方案；不能清理後重建冒稱原成品。
4. 選定獨立保存目的地、私有存取、保留政策、傳輸及容量成本後才複製。候選是私人GHCR或獨立加密離線儲存，未選定／未建立／未上傳。GitHub目前Container registry儲存與流量免費，AWS傳出及實際額度仍須查；免費不等於已授權傳輸。不能把映像tar或私人資料直接放Git。
5. 目的地重新計算tar SHA256，記來源image ID／層清單、目的地物件hash或實際registry digest，保留權限／取回與保留證據。另在不連正式Docker socket的隔離arm64 daemon上核准後load；`load_preview`只產生指令。load後用`verify_loaded_metadata`比對inspect的image ID、OS、架構與逐層順序，另保存隔離daemon來源證據。這才是載入驗證；本輪未做。
6. 啟動容器是另一個步驟。隔離daemon不能有正式DB網路、密鑰、掛載、付款／SMTP／AI授權或正式入口；新空庫、合成資料、關閉workers副作用。不得在正式主機「試跑」workers。

### 資料與整機復原檢查單（未執行）

- [ ] 已核准取得私有備份，下載後用`verify_backup_pair`逐項計算SHA256符合manifest，並保存可用時間／缺口；這個函式不下載、不解壓或還原。
- [ ] 有最新deletions及media-deletions journal；記錄最後事件時間，處理每日上傳之間可能缺少的刪除。
- [ ] 在新建、不服務外界的DB與media目錄還原；不覆寫正式DB。驗證schema、外鍵、訂單筆數及備份時點差異。
- [ ] 重播最新刪除與過期規則，確認已刪會員／照片不復活；再檢查DB媒體引用與檔案一致。
- [ ] Compose完整內容、外部`.env`／env_file、runtime/google-wif.json、素材、TLS／Nginx／DNS及OS／Docker版本均有獨立復原清單。這次只有部分hash／掛載metadata，不宣稱全部已保存。
- [ ] 由秘密管理取得有效授權，不把密鑰寫入Git；付款／SMTP／AI在演練保持關閉。
- [ ] 記錄實測耗時、資料落差與不可恢復範圍。另行核准後才規劃正式切換與回復，先保留新交易。

以上核取是未執行工作，不是替使用者做驗收。

## 2. 限定服務發布與失敗處理

`release_plan.py` 是離線驗證／編譯及注入式狀態機；`ssm_contract.py` 只產生固定請求與解析狀態，沒有AWS連線／送出方法。每批只選一個既有服務、arm64映像、固定instance，前後版都要有離機封存、敏感層與載入證據，同版CI與來源hash。禁止migration／資料復原／設定變更。Compose只改該服務image，`--no-deps --no-build --pull never`；不提供任意shell、URL或遠端pull。

流程契約：同一 `cd/state:release-state/frontend.json` CAS鎖 → 保存核准計畫 → 再查版本與權限／容量 → 先保存dispatch意圖 → 只送一次固定SSM核對碼 → 收取指定command結果 → 主機與四入口必要驗收／來源成品證據 → 同一次CAS封存證據及服務紀錄後解鎖。未改前端與業務證據沿用；5173沿用固定轉址時明列testedThisRun=false。不能把服務commit寫成前端sourceCommit。

|失敗點|保留狀態與處理|
|---|---|
|計畫／CI／映像／容量／基準不符|不送命令；保留檢查失敗；修正受影響項|
|共同鎖CAS衝突|不送命令，不覆蓋他串狀態|
|送出逾時或command ID遺失|保留dispatch意圖；不得重送。由既有管理唯讀權限查固定時間／instance／comment與CloudTrail，確認唯一命令；不給publisher廣泛List或任意shell作為繞路|
|SSM pending/delayed|只以既有ID做有界查詢，等待不表示成功；跨輪先讀狀態|
|主機命令失敗、健康或設定鏈變動、其他服務變動|標recovery-required，持續保留鎖及前版。不得自動rollback、重啟、重送付款／AI|
|主機成功但驗收或封存失敗|保持awaiting-acceptance，僅重做缺少證據；不得因exit=0解鎖|
|需要回復程式版本|同一批鎖下先核對實際主機與schema相容性，再取得明確回復決定；rollbackCommand只是預覽，不自動執行。不得還原舊交易DB|

主機候選補了設定hash與實際Compose鏈事後核對、其他容器ID／版本／運行狀態比對、落盤fsync、禁止同ticket重播、受控PATH與關閉自動回復。root、SSM環境變數和布林approval都不是獨立授權證據。真實安裝前仍必須完成：主機可驗證的共同鎖授權、SSM/STS adapter、root核准bundle供應與撤銷／期限、所有env_file與敏感設定fingerprint、有效Compose單服務差異與entrypoint審查、真實文件hash及版本讀回、CAS evidence adapter，以及隔離整合驗收。上述缺口不能用離線測試代替。

離線測試使用合成tar、假的store／adapter／主機觀測；沒有Docker daemon、AWS API、正式DB、付款或AI呼叫。執行：`python3 -m unittest discover -s ops/cd-services/aws-preparation -p 'test_*.py' -v`。

## 官方依據（2026-11-12核對）

- [Docker save](https://docs.docker.com/reference/cli/docker/image/save/)保存映像層以供後續load；不保存外掛volume、DB或主機全部設定。
- [GitHub Packages計費](https://docs.github.com/en/billing/concepts/product-billing/github-packages)：Container registry目前儲存與頻寬免費；其他服務費用、可用額度及未來政策另查。
- [AWS OIDC條件](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html)、[SSM授權範圍](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ssm.html)、[SSM參數](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-syntax-data-elements-parameters.html)。本包權限候選詳AWS-CD-01.md／json。
