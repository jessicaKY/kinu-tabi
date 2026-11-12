# AWS 第1、2項準備交付

Owner：01a1cd22-a544-7061-aeda-40b0d9543d85。任務KT-AWS-PREP-20261112。前端基準14c1cfa22b2a8b00017de484c0f2252845fd671c；依AGENTS先刷新GitHub權威狀態，active=null。舊串兩任務cancelled僅是交接，本串已獨立登記。

授權：先做AWS保存、復原與發布流程準備；不部署、不切流量、不新增付費資源；新增權限先列具體範圍請本人確認。GCP-CD-01已完成，不重做。未發布01/02及原Mac方案不啟用。沒有其他串通知或新對話。

## 本輪成果與證據

- 收取既有SSM `63c597a1-f794-40e2-82af-d4380a18de3e` 的CloudShell壓縮metadata；成功marker來源的收集程式要求SSM Success/ResponseCode=0後才輸出。沒有重送SSM，也沒有新主機命令。主機觀測04:39:16、metadata04:40:57（2026-11-12台北）；這是前串已取得的結果，非本串重新雲端測試。`output/cd-services-20261112/aws-preparation-metadata.json`。
- 比對上一輪metadata及source manifest：五個image ID、13份設定hash、313筆來源參照相符。52個不同layer ID；映像size合計1,454,246,795 bytes（共用層重複計算，非tar或計費量）。逐服務、掛載、啟動命令與缺口：`aws-restore-inventory.json`。
- 既有S3備份存在／大小配對／SSE及保留metadata確認；沒有下載DB／照片、重新算內容hash、還原或觸發備份。7日保留、versioning未啟用、每日journal與非同時快照限制均已列明。
- 完成準備工具與流程：`ops/cd-services/aws-preparation/`。映像tar逐層hash與敏感模式檢查不解壓；save/load只產生預覽。發布狀態機補完成與證據封存契約，主機補事後設定鏈／其他服務核對、fsync／重播保護，並將真實執行入口強制停用。具體權限候選AWS-CD-01及SSM固定文件皆未套用。
- `aws-preparation-tests.txt`：34項離線正負測試通過。合成tar、假的host/store/adapter；不稱真實SSM、Docker載入、GitHub OIDC或正式發布測試。前端未修改，不重跑業務／付款／AI。
- 官方查核修正舊AWS信任範圍認知：目前可用actor_id等GitHub claims；候選新增immutable actor/repo/owner與ref/workflow名稱，仍明列workflow名稱不是workflow_ref路徑、GetCommandInvocation只能區域限制而非instance資源隔離。

## 交付範圍與未完成項

第1、2項的盤點、復原清單、限定流程候選與離線測試已備妥。不能稱整套第四步或可上線發布器完成。實際映像離機保存、敏感層人工審查、隔離load／DB與journal還原、設定與秘密復原、IAM設定／STS交換、主機安裝與共同鎖可驗證接線、真實SSM／CAS evidence adapter及正式部署均未完成。

唯一操作說明：`ops/cd-services/aws-preparation/README.md`；新增權限精確範圍：`AWS-CD-01.md`／json。不把候選當新增權限授權；沒有設定AWS IAM、上傳image或啟用SSM文件。

來源保存沿用使用者既有私人Git保存授權，僅新 `cd/aws-preparation-20261112` 分支，parent為既有未啟用候選c0e1b88；不推main/server/current。保存前檢查workflow觸發／Vercel cd/*停用與遠端唯一鎖；保存manifest、結果與遠端查核以 `output/cd-services-20261112/aws-candidate*.json` 為準。失敗保留intent與鎖，不盲重送。

本輪無正式部署／新雲端資源／付費生成／付款／私人資料下載。正式前端14c1cfa與GCP現況沿用既有證據，本輪未冒稱四入口新實測。

## 遠端保存批准阻擋

`save_aws_candidate.py` 唯讀preflight成功：17檔、候選分支未存在、main/server/current及parent均相符、cd/*部署停用、沒有開啟PR，工作流程觸發條件符合來源保存限制。`--save`在建立程序前被自動批准審查拒絕，理由是本批含AWS主機／服務／復原metadata，審查未認定有可信的明確目的地外傳授權。沒有取得雲端鎖、建立commit／branch或送出資料；不能把它記為保存成功。

已向本人列出私人repo、新分支、17檔內容類型及排除秘密／DB／照片，詢問本批保存授權。等待回覆期間只完成本機核對；不換工具或間接方式繞過。若只留本機，保存狀態維持local-only，這項候選不是另一台機器已可取得的離機備份。AWS-CD-01權限設定仍另待授權，不混入這次保存詢問。

2026-11-12台北08:33，本人回覆：「同意保存這批 17 個檔案」。授權目的地為私人jessicaKY/kinu-tabi之cd/aws-preparation-20261112；內容包含已列出的AWS metadata與程式／文件／測試，排除密鑰值、DB與照片。沿用此明確新授權接續一次保存；不擴張為IAM設定、安裝或部署授權。

## 保存完成（本次準備交付，非第四步上線）

已持同一cd/state鎖保存私人分支`cd/aws-preparation-20261112`，commit **5dc89d7dc91ef740951e185644da4a58b802e7af**。17份遠端blob逐項符合保存快照，Actions=0；Vercel官方連線工具以相同SHA／分支查到deployments=0。main仍14c1cfa、server/current仍3b82c778；遠端awsPreparationCandidate已記錄、active=null。結果`aws-candidate-result.json`及`aws-candidate-final-check.json`，保存當時逐檔hash見`aws-candidate.json`。此note的本段為完成後本機補記，不冒稱已包含在先前commit的note快照內；遠端完成證據已在cd/state保存。

34項離線測試通過；只對新增準備邏輯做正負驗證。第1、2項準備包已交付並離機保存，實際五個服務映像仍未離機備份；兩者不可混稱。AWS-CD-01仍是未核准／未套用的候選，後續需另依具體範圍決定；沒有待本人操作的登入步驟，故本輪未開互動教學。

## 接續步驟四（2026-11-12 13時後）

使用者問步驟三是否完成，完成後接續第四步。已刷新權威：前端14c1cfa／成功run43086254040、active未占用；第三步已完成。沒有將此一般接續指令視為撤回先不要設定權限／部署的限制。

新增`ops/cd-services/aws-identity-review/review_identity.py`與9項離線正負測試，log為`aws-identity-review-tests.txt`。工具只有AWS讀取方法；固定帳戶／role／provider／SSM document與主機，錯誤不能當資源不存在，遇同名資源不覆蓋；讀回比對完整trust／inline policy、額外policy、OIDC audience及文件內容。四個設定請求只作預覽，不發送；真實setter／批准與共用鎖仍未執行。新增檔只保存在本機，不包含於已核准保存的原17檔commit，不擴張該次GitHub上傳授權。

嘗試在既有CloudShell貼入限定唯讀查核時，AX初始畫面仍是舊終端；沒有新輸出，改看實際截圖發現AWS已登出。沒有宣稱查核成功，也沒有新SSM主機命令。點「Sign in again」被自動批准審查拒絕，理由為未明確授權代理重新登入；沒有繞過或改用其他登入路徑。已準備本人登入內嵌教學，等待本人登入後再唯讀核對；登入不等於AWS-CD-01設定批准。

下一步：本人登入 → 執行既有唯讀preflight一次並保存結果 → 取得明確AWS-CD-01設定授權（包含A5讀取範圍限制）後，才準備實際設定及同鎖讀回。不得重跑GCP、推main、安裝發布器、部署或新增付費資源。

## 已確認流程圖與八步完成後目標（2026-11-12）

使用者表示上一張流程圖可以、先保留，並詢問按原八步全部做好後的CI/CD樣貌。原圖原樣另存`ops/cd-services/diagrams/cicd-current-accepted-20261112.mmd`；目標另存`cicd-target-after-eight-steps-20261112.mmd`，不覆蓋原圖。從原串01a1caae-4350-7220-99a8-469ec90e5021的01a1cab3-5b96-76e1-84ea-5c56c010641a回合核對八步：現況、批准、復原材料、身份與鎖、前端、MCP、API/workers、驗收。後來稱「第三步前端／第四步服務」為接續實作批次編號，不混同最初八步。

目標沿用已選GitHub免費雲端執行、本人手動確認、單一鎖及逐服務固定成品；不是Mac常駐發布。失敗只有事先核准且通過演練的相容程式回復可自動處理，資料庫還原另案；不宣稱現有已自動回復。三分支表示有改才更新，跨服務按相容順序執行，未改功能沿用證據。5173未變仍沿用固定轉址證據，若轉址修改則須本機驗收。這次只保存本機示意圖，未設定權限／部署／切流量／新增付費資源，也未擴大原17檔上傳批次。權威刷新前端仍14c1cfa、cloudPublicationLocked=false、recoveryRequired=false；AWS登入阻塞不變。

## 無登入接續原八步的第6、7、8步（2026-11-12）

本人在外無法登入，要求先處理六七及後續。已完成一批可離線進行的程式準備，資料夾`ops/cd-services/offline-release/`；不把後續接續當部署／權限授權。只保存本機，未加入原已批准17檔GitHub上傳批次，亦未修改正式來源或啟用workflow。

- 第6步：`mcp_plan.py`完成固定MCP服務／不可變映像的請求編譯及讀回檢查。建立候選時保留舊revision的100%正式流量，只給候選0%標籤；保存原完整template的其他設定，etag與基準hash綁定。候選穩定、相同映像、無副作用檢查證據通過，才產生只改traffic的提升請求預覽。拒絕latest／其他registry、未穩定結果、漂移設定及錯誤候選；無HTTP呼叫。完整template可能含機密，因此只在記憶體處理，本批未讀雲端設定值、未保存真實request body。實際probe收集器、可信證據解析及共同鎖接線未完成；指紋欄位不是證據真實性的替代。
- 第7步：`aws_gates.py`重用既有AWS計畫編譯器，再加入資料schema、備份／相容證據、維護窗口、逐服務且綁定現行image／ticket的排空閘門。只看到activeWork=0不能過關，還須確認新工作不再進入、未知結果為0，停止接新工作的保護維持至驗收完成。所有結果mayExecute=false，舊host_executor的PREPARATION_ONLY未解除，未改worker業務程式。`audit_workers.py`按已保存正式source manifest選取符合hash的來源，四個入口均核對成功；try-on使用已封存blob，未把較新的開發副本當正式版。四個入口均有持續迴圈，本次靜態入口檢查未見明確signal handler；這不代表已證明全部依賴的行為，更不是線上排空。可信排空／停止接新工作／恢復接收協議仍須實作及實測，不承諾零停機。
- 第8步：`drill.py`為只接受MemoryStore的離線演練器，不匯入GitHub Store、不提供雲端發送器。以與現有active/published相同的CAS概念演練排隊、固定批准、先記意圖再送一次、回應遺失不重送、失敗保留鎖、不跳過驗收、封存失敗不得完成。成功紀錄明標offline-drill-not-production，不改正式服務ID，也未冒充實際原子GitHub封存或安全自動回復已完成。

新增29項測試通過（含多組拒絕案例）；指令`python3 -B -m unittest discover -s ops/cd-services/offline-release -p 'test_*.py' -v`。只跑新發布邏輯，未重測未改業務／付款／AI／前端。測試證據`output/cd-services-20261112/offline-release-tests.txt`；靜態來源報告`worker-drain-source-review.json`；交付逐檔指紋與六七八分項缺口`offline-release-delivery.json`。交付hash已核對，正式前端仍14c1cfa，鎖未占用、無recoveryRequired。

尚需登入／另次具體授權才能完成：GitHub真實OIDC交換；AWS-CD-01設定；離機映像與隔離復原；發布器安裝與可信證據、排空收集、共同鎖雲端接線；限定版本首次部署及必要驗收。另有不依賴AWS登入但尚待審閱的MCP來源到映像建置／保存路徑：現有GCP-CD-01只有registry reader，不能當成已有上傳權。原八步6/7/8均未標完全完成。現階段本人無需登入或輸入憑證。

官方API欄位核對（本輪唯讀查文件，未登入Google）：[Cloud Run PATCH](https://docs.cloud.google.com/run/docs/reference/rest/v2/projects.locations.services/patch)的updateMask／allowMissing／forceNewRevision，以及[Service](https://docs.cloud.google.com/run/docs/reference/rest/v2/projects.locations.services)的etag、reconciling、terminalCondition、trafficStatuses、固定revision流量及tag。一般候選請求會建立雲端revision並可能用掉額度，即使0%正式流量也須部署授權；本輪僅產生合成測試資料，未送出任何此類請求。

## 四項不用登入的剩餘工作收斂完成（2026-11-12，本機候選範圍）

本人要求「不用登入，還能繼續做的事項把它做完」。本輪完成上一則列出的四項本機候選／驗證，不再將「只有第一批函式」說成無登入工作已全部做完。可審閱交付索引為`output/cd-services-20261112/offline-completion-manifest.json`；此檔取代前一批`offline-release-delivery.json`作為本機候選最新索引，舊檔保留歷史。四項local-complete不等於第6/7/8步正式接管完成。

|項目|本機完成內容|驗證|
|---|---|---|
|L1 共同鎖與證據封存|SharedStore固定既有repo/cd-state/frontend.json；Controller與ProviderDriver接MCP stage/promote及AWS固定SSM請求；EvidenceStore讀取實際內容核對hash、版本、用途、時間及核准收集器；host_authority分開驗全域batch ticket與服務ticket|本機GitHub/GCP/SSM協定替身完成同一批流程；CAS衝突、不同ID、回應遺失、封存原子性、正式前端版本不被覆蓋均驗證。真實HTTP/身分/主機安裝尚未啟用|
|L2 背景工作停止接新工作、排空與恢復|worker_fence持久化狀態、檔案互斥、預設暫停、工作開始前fsync、驗收前不resume、換image使舊程序失效；quiescence只讀schema與未知交易/生成/郵件aggregate count，結合仍持有的來源端停止接收證據；產出四個精確來源overlay/patch|競爭claim、工作進行中freeze、真實子程序直接退出留下active、未知結果阻擋、重啟仍暫停；四份patch已在臨時目錄用git apply --check與實際套用，後續hash/語法符合；未改正式app|
|L3 MCP固定來源建置與保存|從14c1cfa固定Git物件讀取17份必要來源，生成133120 bytes deterministic context tar；linux/amd64與原固定基底；buildx及skopeo只產生預覽；OCI不解壓至磁碟、逐manifest/config/layer/diff_id核對，拒絕路徑穿越/多餘blob/錯架構，敏感內容不輸出；複製前重算封存hash|合成OCI正反案例及digest保留；真實來源包已產出；未取回私人基底、未建Docker映像、未上傳/新建builder，也未將合成映像稱正式成品|
|L4 中斷及回復測試|完整本機串接、來源/成品/證據被換阻擋、發布意圖先保存、回應遺失不重送、封存完成回應遺失後以狀態辨識完成；軟體回復要求明確批准與相容證據，再逆序產生候選，不改DB|共66項本機測試通過（含前批29項與新增37項），0失敗/0跳過。回復只產生可審查計畫，不自動回復真實服務|

統一可重現入口：`python3 -B ops/cd-services/offline-release/run_offline_checks.py --output output/cd-services-20261112`。測試期間禁止socket connect/connect_ex；只有合成資料、記憶體協定替身及臨時檔案/子程序，不調用雲端或Docker。最終結果`offline-full-tests.json`與`offline-full-tests.txt`；先前components/integration logs為分階段紀錄。測試範圍是新CI/CD/排空邏輯，沒有重跑既有付款、生成、會員或前端旅程。

部署候選位置：`ops/cd-services/offline-release/`；worker修改包`output/cd-services-20261112/worker-fence-candidate/`；MCP來源建置包`mcp-build-candidate/`。來源查核使用已封存正式檔案：try-on-worker採d99d816的blob；payment-reconcile的orders採該服務實際f875efc版本，不借API較新副本；原開發程式一律未覆蓋。排空控制目錄需在安裝時給受控身分與持久掛載，所有同角色程序必須使用同一目錄；API維護期間的來源端停止接收亦須實際設定核對。本機計數不能代替真實DB/provider結果，unknown不可自動清除、重送或強制放行。

本輪另補檢查：不允許證據夾帶未知欄位/原始設定；原始Cloud Run template只留執行記憶體，合成敏感字串不出現在Git狀態/封存測試輸出。可信收集器hash是完整性約束，生產時仍需受保護執行環境及真正平台讀回，不能把任意JSON填true就當實證。若線上API回傳/主機配置與本機模型不同，啟用時須停止修正，不能跳過驗收。

接下來剩的是具體授權、安裝與雲端實證：AWS登入與另核准AWS-CD-01；GitHub真實OIDC；最新metadata／同鎖主機讀回通道；受保護安裝與持久掛載／維護窗口；實際映像取回、建置、敏感層審查、離機保存及隔離復原；GCP registry寫入範圍另審（現有只有reader）；候選整合/啟用及首次指定部署/流量/四入口驗收。新批來源保存亦未包含原17檔授權。本機完成不承諾任意歷史可還原、零停機或所有權限已備妥。

本輪未重試AWS登入、未更改IAM、未取得正式發布鎖、未推Git分支/main、未上傳新候選、未部署或切流量、未新增付費資源。原host_executor的PREPARATION_ONLY仍保持true，沒有新增可直接執行正式部署的CLI或啟用workflow。

本輪官方格式依據：[GitHub非force更新ref](https://docs.github.com/en/rest/git/refs)、[Docker OCI exporter](https://docs.docker.com/build/exporters/oci-docker/)、[OCI image layout](https://github.com/opencontainers/image-spec/blob/main/image-layout.md)、[Cloud Run linux/amd64執行契約](https://docs.cloud.google.com/run/docs/container-contract)、[skopeo preserve-digests](https://github.com/podman-container-tools/skopeo/blob/main/docs/skopeo-copy.1.md)。只讀官方文件，未取得新登入或憑證。

## 本人表示可能已登入後再次確認（2026-11-12 18:04 台北）

本輪已先成功刷新GitHub權威與任務登記，正式前端仍14c1cfa、無共用發布鎖／recoveryRequired。檢查目前Chrome Jessica profile的兩個既有CloudShell頁，均顯示所有AWS分頁已登出；重新載入本串分頁後直接導向AWS IAM登入表單，故不是只依賴舊頁面提示。尚未確認有效登入，未執行STS或identity preflight；保留登入頁供本人操作。未填入憑證、未再點登入、未設定權限、部署、切流量或新增付費資源。結果保存aws-login-check-20261112T100428Z.json；狀態維持登入阻塞。本次僅追加觀察紀錄，不修改已封裝的45檔候選包或沿用其hash冒稱包含本次紀錄。

## 登入成功與真實 AWS-CD-01 唯讀前置查核（2026-11-12 18:42 台北）

本人回覆「登入了 繼續執行」。恢復既有CloudShell後，STS實際回傳預期帳戶478815938270；沒有收取或保存憑證。以既有review_identity.py執行IAM/SSM限定讀取，觀測時間2026-11-12T10:42:57.586432+00:00，固定region ap-east-2。GitHub OIDC provider、kinu-github-services-publisher角色、KinuPublishApprovedService文件均不存在；指定主機i-0822339ee16c1a738為Linux/Online，Agent3.3.5390.0符合候選要求。preflightPassed=true；writes=0、hostCommands=0。原CloudShell region顯示Sydney，但本次API明確指定ap-east-2。

證據aws-identity-preflight-live-20261112.json已保存，本機以原候選重算結果完全相符；四個設定請求另存aws-identity-setup-preview-20261112.json，candidate SHA256 766dc036778d16d63929591ae70d458f9decfe22fb5c6257a767e417cd3c9fe3。這是新增provider、role、inline policy、SSM document的預覽，不是已套用；實際套用前須本人明確批准AWS-CD-01與同一共用鎖，重新讀取確認無漂移／同名資源，禁止覆蓋。登入阻塞已解除，目前待具體權限批准。

未將「登入了繼續」當成撤回先不要設定權限／部署等限制；未新增IAM/SSM資源、未SendCommand、未安裝host executor、未部署/切流量/建付費資源、未GitHub上傳新檔。前端權威仍14c1cfa。保留A5 GetCommandInvocation Resource *及同名workflow可能重用的已知風險；GitHub真實OIDC與同鎖主機授權仍待後續驗證，preflight通過不代表完整CD可上線。

## 第4步 AWS-CD-01 已設定與讀回（2026-11-12 20:28 台北）

本人回覆「同意套用 AWS-CD-01 並核對」，批准的是既有候選SHA256 766dc036778d16d63929591ae70d458f9decfe22fb5c6257a767e417cd3c9fe3。新增一次性apply_identity.py與coordinate_identity.py；4項新設定測試通過，執行時亦意外帶入9項原review測試，全部13項通過，後已修正test import避免未來重複發現。新增測試涵蓋批准/候選/時限不符、失敗不接續、已有journal不重送、讀回漂移阻擋；沒有重跑業務功能。

同一GitHub cd/state共用鎖於2026-11-12T12:26:45.283855+00:00取得並再次讀回。CloudShell第一次貼入前因閒置斷線，工具確認沒有送入；重新連線後只送一次。CloudShell執行新鮮唯讀preflight，再依原預覽建立GitHub OIDC provider、kinu-github-services-publisher role、KinuFixedServiceRelease inline policy、KinuPublishApprovedService v1 document，共4項AWS寫入；每項先fsync意圖，SDK total_max_attempts=1。本人核准範圍外API不在setter。完整讀回時間2026-11-12T12:28:10.319015+00:00，trust/權限/無額外policy/document內容完全符合。證據aws-identity-setup-verified.json、畫面aws-identity-setup-verified.png；CloudShell持久journal為kinu-aws-cd-01-setup-20261112.jsonl。

驗證成功後已把AWS-CD-01結果保存於同一GitHub權威serviceIdentities，釋放共用鎖並讀回。proof沿用readback函式的writes=0意指「讀回本身0寫入」，不代表本批0變更；實際setupRequestsAcknowledged=4。沒有SendCommand、安裝host executor、部署、切流量、付款/AI生成、新付費資源或應用程式來源上傳。GCP權限未重做。

編號對照：AWS-CD-01是原八步第4步「發布身分與共用鎖」中的AWS權限批次，不是第1步；沒有獨立AWS-CD-0批次。第4步尚須GitHub真實OIDC與主機可驗證的同鎖授權；第7步API/workers與第8步整套接管尚未完成。

本輪續做aws-services-cd.yml及github-services/aws_identity_check.py候選：固定main/本人/手動/attempt1/額度，短期900秒身分，使用AWS CLI stdin接收token而不寫token檔/命令列，清除ambient AWS config/endpoint/proxy，僅STS交換/GetCallerIdentity與固定SSM GetDocument；無SendCommand/IAM修改。聲明本機decode只作範圍檢查，簽章由STS驗證。10項新測試通過，另在擬GitHub資料夾結構下同10項通過，證據aws-oidc-candidate-tests.txt及aws-oidc-repository-layout-tests.txt；後者核對真正打包路徑。本機候選未保存新GitHub分支、未整合main、未啟用/dispatch，不能宣稱真實OIDC已通過。前次66項離線證據沿用，未重跑。

官方依據：https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html （GitHub actor_id/repository_id/repository_owner_id/ref/workflow）；https://docs.aws.amazon.com/IAM/latest/APIReference/API_CreateOpenIDConnectProvider.html （ThumbprintList可省略由AWS取得）；https://docs.aws.amazon.com/cli/latest/reference/sts/assume-role-with-web-identity.html （無長期憑證、最短900秒）；https://docs.aws.amazon.com/cli/latest/userguide/cli-usage-parameters-file.html （file://輸入）。本次是依候選設定，未為新功能擴大角色權限。

續查指定EC2既有instance profile與IAM政策（2026-11-12T12:34:39Z）：AppRole已有指定bucket的GetObject/PutObject/DeleteObject/ListBucket與既有Secrets Manager來源讀取，未讀秘密值、未新增權限。政策保存aws-host-profile-readonly-20261112.json，僅本機，不加入本次候選上傳。可評估沿用主機S3取件能力，但新GitHub publisher沒有S3寫入權，且主機獨立確認私有GitHub共用鎖的通道仍未完成；不把IAM設定完成誤稱第7步完成。下一個可審閱批次為新候選來源保存，不啟用workflow；後續安裝、成品通道與正式切換須各自具體化後才申請批准。

保存前真實AWS CLI輸入驗證發現file:///dev/stdin回傳252／Invalid JSON，未觸發AWS寫入；失敗保留記錄，原「stdin候選」已修正為Linux memfd匿名記憶體檔案，以/proc/self/fd傳入可seek的JSON，token不放命令列或磁碟。CloudShell實際唯讀GetCallerIdentity驗證memfd通道成功並回傳預期帳戶；這只證明CLI輸入通道，不是GitHub OIDC。修正後10項受影響測試及擬GitHub目錄同10項通過；workflow以Psych解析確認只有手動事件且共用concurrency。原66項證據沿用。

本人另明確回覆「同意保存這批 42 個檔案」至私人jessicaKY/kinu-tabi的cd/services-cicd-20261112，僅保存、不改main、不啟動Actions或部署；保存前上述修正仍在同42檔範圍，已向本人說明。後續以services-cicd-save-candidate.json最終逐檔hash固定；保存結果另存services-cicd-save-result.json，不把來源保存當正式接管。GitHub共用鎖與Actions concurrency作用不同：前者保存跨工作流程/中斷恢復狀態，後者排隊；舊Mac鎖不啟用。
