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
