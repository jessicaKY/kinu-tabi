# AWS 測試部署配置（2026-10-23）

狀態：本機核心已驗收；範本已通過 AWS `ValidateTemplate`（回傳 `CAPABILITY_IAM`）。目前僅唯讀盤點，尚未建立計費資源。`ValidateTemplate` 只驗證範本結構，不代表全部資源一定能成功建立或服務已驗收。

## 擬建立內容

- 區域：台北 `ap-east-2`；Stack：`kinu-tabi-test`。
- 全新 VPC、1 個網站子網、2 個無對外路由的資料庫子網，與現有 `taipei-day-trip` 分離。
- EC2 `t4g.small`（2 vCPU、2 GiB）、20 GB 加密 gp3、固定 IPv4。CPU standard 模式，避免 unlimited 額外 CPU 點數費。
- 公開 80（憑證驗證／轉 HTTPS）與 443（網站／API）；不開 SSH、8000、5432。透過 AWS Systems Manager 管理。
- 私有 RDS PostgreSQL 16.15，`db.t4g.micro`、Single-AZ、20 GB 加密 gp3、自動備份 1 天（免費方案限制）；另以私有 S3 保留 7 天的每日匯出；只接受這台應用主機連線。
- 兩筆 Secrets Manager：RDS 自動管理密碼與測試應用設定。EC2 角色可讀這兩筆 secret，並存取本 Stack 私有 S3。沒有 AWS 靜態 Access Key。
- S3 私有加密封存發布檔與備份，全面封鎖公開讀取；發布檔 14 天、備份 7 天自動清理。
- 不建立 NAT Gateway、ALB 或多區 RDS；不變更另一專案主機／IP／安全群組。

## 官方價格與預算

2026-10-23 透過登入後 CloudShell 的 AWS Price List API 查詢台北區 On-Demand，以下以 730 小時／月估算。未套用免費額度、稅、匯率與優惠；非帳單上限。

| 項目 | 單價 | 每月估算 USD |
|---|---|---:|
| EC2 t4g.small Linux | 0.0194／小時 | 14.16 |
| RDS db.t4g.micro PostgreSQL | 0.023／小時 | 16.79 |
| EC2 gp3 20 GB（基本 IOPS／吞吐） | 0.0864／GB月 | 1.73 |
| RDS gp3 20 GB（基本 IOPS／吞吐） | 0.124／GB月 | 2.48 |
| 公開 IPv4 1 個 | 0.005／小時 | 3.65 |
| Secrets 2 筆 | 0.40／筆月，API 另計 | 0.80 |
| 固定部分小計 | | 39.61 |

少量 S3、請求、快照、日誌及流量另計，建議先抓 **US$45／月**；到 10/26 的短期測試抓 **US$6～8**，先以 **US$10 作本輪檢視門檻**。這不是自動停機或帳單硬上限；若使用量或資源需求改變，先停下新增資源並重新確認。

帳號 UI 當時剩餘 **US$65.52** 額度，是所有專案共用；不能將它全部當成本專案可用額度。現階段不建議升級、預付、Reserved Instance、Savings Plans 或付費支援。若 AWS 限制免費方案使用特定服務，先回報實際限制與替代費用，不自動升級。

官方參考：[EC2](https://aws.amazon.com/ec2/pricing/on-demand/)、[RDS](https://aws.amazon.com/rds/postgresql/pricing/)、[公開 IPv4](https://aws.amazon.com/vpc/pricing/)、[Secrets Manager](https://aws.amazon.com/secrets-manager/pricing/)。機型／儲存費率來自當日 Price List API，非網頁靜態廣告價。

## 部署與資料範圍

第一輪只匯入核准目錄、款式／庫存與測試場次，不上傳本機會員、真實預約、聯絡資料、私人照片／AI結果、刪除日誌、完整 .env 或 Google ADC。

為減少測試階段跨來源配置，擬暫時由同一台 Nginx 提供 React 靜態檔與 /api 代理；原規劃 Vercel 前端可在正式發布前接回，不算 Vercel 已交付。API 與 worker 使用同一個鎖定版本的 Docker image。測試站保持清楚標示，TapPay 正式環境不啟用。

HTTPS 優先確認是否有可用網域；也已確認 Let's Encrypt 支援固定 IP 的短期公認憑證（Certbot >=5.4）。若使用 IP 憑證，必須自動續期、重載 Nginx，並驗證 Firebase 登入與手機連結。未通過前不能稱公開端到端驗收完成。[官方說明](https://letsencrypt.org/2026/03/11/shorter-certs-certbot.html)

正式寄信需另外將現有 Gmail 應用程式密碼送入此帳號的 Secrets Manager，讓 lifecycle worker 寄指定測試信；不把密碼放進原始碼／S3發布包／聊天／CloudShell命令輸出。Google AI 與 TapPay sandbox 機密亦需按需單獨設定；未設定時不執行生成或銀行交易。

私有 S3 目前只規劃發布／備份用途；現有媒體程式仍是檔案儲存。正式私有媒體 S3 適配、清理與刪除防復活需要另驗，不能因建立 bucket 就標完成。

## 建立前確認與後續驗收

1. 確認本輪 US$10 檢視門檻與本範本的公開 80/443、EC2 執行角色及兩筆 Secret 存取。
2. 建立全新 Stack（需要 CAPABILITY_IAM），等待完成後核對 EC2／RDS／網路隔離，記錄真實 ID。
3. 設定 US$10 費用通知（費用告警不會自動封頂），只針對新專案加標籤；核對告警是否支援依標籤及該帳號 Free Plan。
4. 以已驗收版本發布，TLS 驗證 RDS，建立獨立應用資料庫帳號；僅目錄與測試場次初始化。正式服務不能直接使用 RDS master。
5. 驗 HTTPS、登入權限、目錄／切圖、草稿報價／保留重整取消、通知連結與 QR／門市履約。真實 Sandbox 交易與實寄須沿用指定測試帳號／收件人並分開記錄。
6. 接 Cloud Run MCP 與本機 Codex，完成後才執行已約定的最後一張真實生成。

## 停用／回滾

先保存當前應用資料庫、最新刪除日誌與媒體狀態，再回到已鎖定映像與相容 schema；不得把本機舊資料直接覆蓋雲端新交易。

停止 EC2／RDS 後仍有磁碟、IPv4、備份等費用，RDS stop 也非永久停費。刪 Stack 前要先確認保留策略；範本會保留 EC2 root volume、S3、AppSecret，RDS 建快照，這些持續計費，清理要逐項列出確認。

## 最新授權與帳務查核

使用者已允許現有 Gmail 寄件專用密碼傳至此 AWS 帳號的 Secrets Manager，僅供指定測試收件人。資源建立問題尚未答「核准」，使用者先詢問是否已超過 6GB 免費空間，因此未建立資源。帳務首頁明確顯示「Your free plan account does not get charged」，本月顯示的 US$9.19 是成本統計，不等於待繳帳款；此輪沒有改付費方案。

免費方案明細再次查核：US$65.52 remaining，Days remaining 104 days，未用完。AWS 免費方案是最長六個月及抵用額度，不是統一 6GB 空間池；本輪預估消耗既有額度，尚不需加購。截圖：`kinu-tabi-react/docs/qa/aws-free-credit-2026-10-23.png`。

發布準備：React 同來源正式建置通過（信用卡提交未啟用）；本機 Docker release image `kinu-tabi-release:KT-20261023-core-accepted`，image ID `fb4230750701`，已核對程式可匯入、RDS 官方 CA 可解析，且不含 `.env`、私人媒體或刪除日誌。上述仍不是雲端部署完成。

第一次建立被 RDS 拒絕：`The specified backup retention period exceeds the maximum available to free tier customers`。AWS 已自動回滾，尚未建立應用主機／資料庫。修正範本為 RDS 自動備份 1 天，另需啟用每日匯出至私有 S3 保留 7 天，並實際還原驗收後才可標備份完成；不升級 Paid Plan。

回滾後只有空的發布 bucket `kinu-tabi-test-artifacts-gbimmvhmq9yy` 與自動產生的 AppSecret 保留。重試 Stack 使用 `kinu-tabi-test-r2`，透過可選 ExistingBucketName／ExistingAppSecretArn 參數沿用兩者，不另建重複 bucket 或 secret。原失敗 Stack 保留供追溯；既有台北一日遊完全不變。

## 實際建立結果

Stack `kinu-tabi-test-r2` 已 `CREATE_COMPLETE`；EC2 `i-0822339ee16c1a738`，測試固定 IP `43.213.13.28`；RDS `kinu-tabi-test-r2-database-g6xb0l07oytx` 已 available／PubliclyAccessible=false／自動備份1天。主機bootstrap已Success，Docker25.0.16、Compose5.6.0、Nginx1.30.5及發布映像已載入。尚未代表HTTPS／網站／整體雲端驗收完成。

費用標籤告警目前未成立：AWS Billing尚未發布新Project標籤，UpdateCostAllocationTagsStatus回Tag keys not found。不得宣稱已建立US$10告警或硬上限；需待標籤可用後啟用並驗證。帳號仍Free Plan，不自動升級。

已完成雲端資料初始化：專用kinuapp角色及verify-full TLS驗證通過，0017遷移、核准目錄／兩店庫存已匯入。首次私有S3備份 `backups/kinu-test-20261022T171240Z.dump` 成功；每日備份timer啟用。S3還原驗收已送到獨立資料庫，結果待確認。Let’s Encrypt v1.8條款與提供聯絡信箱已獲使用者明確同意，首次驗證因公開目錄讀取權限403失敗，已修正後重試；沒有略過憑證檢查。

**雲端還原驗收已通過**：從私有 S3 下載首份 dump，還原至全新、不對外服務的 `kinu_restore_20261022171714`。0017、有效和服6／腰帶3／預約0，以及stores、kimonos、belts、kimono_inventory、belt_inventory、inventory_units六表逐列與來源完全相同；未覆寫kinu_test。最新刪除日誌已套用（目前0筆）。證據在主機 `/opt/kinu/runtime/backups/restore-evidence.json`。

## 公開站發布修正與區域確認

HTTPS已成功申請（有效至2026-10-29）、續期timer已啟用、API健康檢查ok／database connected／0017。首輪瀏覽器發現空的VITE_API_BASE_URL會使現有前端apiConfigured=false，故已用明確 `https://43.213.13.28` 重新建置；修正包 `web-api-config-fix.tar.gz`（225190 bytes，SHA256 a558bf35799dba139902494157aaacf4c5b8d9ee2c2c1849388f564d5fb7d35e）本機完成，後續已依下段記錄發布。

雪梨CloudShell上傳確認未通過，沒有改用其他方式繞過。使用者要求ap-east-2並同意台北CloudShell；實際AWS頁面明確顯示Taipei不支援CloudShell。使用者後續明確同意台北S3直接上傳、台北SSM發布的方案。既有EC2/RDS/S3/Secrets全部在ap-east-2，不在雪梨。不要再擅自上傳至雪梨或改用其他地區。


## 2026-10-23 01:34 台北修正發布驗證

使用者確認不影響老師要求的 EC2／RDS／S3 後，授權依台北 S3＋Systems Manager 方案執行。225190 bytes 修正包已直接上傳台北私有 S3；SSM `9a7fa1e7-a4a7-4b9d-829a-e39b4a6906d1` 僅指定測試 EC2，回報 Success／response code 0，主機 SHA256 校驗 OK，HTTPS API／資料庫／0017 正常。原 index 保存在 `/opt/kinu/releases/pre-api-fix-index.html`，舊 assets 未刪除，可還原前端入口。沒有新增主機、擴大權限或升級方案。

公開 Chrome 瀏覽器已驗證女生三款、男生三款與三款腰帶；沒有重複舊款選項或圖片上方多餘性別按鈕。白底紫玫瑰＋淡藍紫粉飾腰帶圖片及 NT$12,300 正確，預約連結攜帶兩者 SKU；男生深藍素雅圖片及預約帶入亦正確。會員登入後的報價／保留／取消、雲端實寄與 QR 仍待驗收，未標整體完成。TapPay、AI、MCP 維持關閉。

CloudShell 不在目前老師交付計畫的必要項目；此限制不影響 EC2／RDS／S3 部署，但 Vercel 前端、私有媒體 S3 適配及其他原定外部驗收仍需分別完成。


雲端會員瀏覽器追加驗收：已驗證信箱會員登入成功；女生F2＋淡藍紫粉飾腰帶帶入逐人搭配，東京2026-10-25 09:00，後端報價NT$12,300。成功建立hold，重整同筆，倒數9:52→9:37未延長；取消成功回到摘要且URL移除hold。沒有提交付款、沒有成立預約，故未寄成功信或發有效QR，雲端通知／QR仍待成立預約流程驗收。證據：aws-member-hold-2026-10-23.png、aws-member-hold-cancelled-2026-10-23.png。


## Sandbox雲端設定與目前阻擋

使用者明確允許既有Sandbox Partner Key／Merchant ID存入台北AppSecret，並以測試卡走預約、指定Gmail通知、QR及取消退款。已透過Secrets Manager UI新增欄位，不修改既有SMTP／DB憑證；執行腳本enable-sandbox-host.py只套用Sandbox，正式READY固定false、備份原app.env，無資料遷移。SSM ddf07206-5194-4db4-a6de-bf2dca2a6265 Success，SHA256 447a519e1f6a881c87bec003423e082fd189fa3314263252bcf4e674925f9f05，payment capability=true。

瀏覽器已建立11/3測試hold，供超過七天全退規則驗收，但TapPay iframe顯示about:blank、無提示文字，提交鈕維持disabled。未提交交易、未生成有效票券、未寄成功信。Portal唯讀核對App Domain Name=*，故不是缺少此站網域。iframe尺寸正常、官方欄位URL可直接開啟、console未見付款錯誤；等待使用者確認自身瀏覽器畫面，尚未確定根因，不繞過安全欄位建立假成功交易。Vercel目前尚未登入／部署。


付款欄位後續正常載入：Chrome切至前景後已看到卡號／效期／安全碼，未修改瀏覽器安全設定。無法僅憑此認定根因。使用官方Sandbox 4242測試卡成功成立KBF5755D43377BCD5B（11/3東京09:00，F2＋腰帶，NT$12,300）；後端狀態CONFIRMED／AUTHORIZED，動態QR已實際顯示，通知Email=SENT。等待收件人確認信內HTTPS票券入口，再取消此專用Sandbox單驗授權撤銷，不把授權狀態說成已請款或真實扣款。Vercel已登入jessicaky並發現既有kinu-tabi專案，尚未部署新版React。


使用者要求暫略過原信箱的收件確認、保留測試預約；之後明確要求改寄phys21975@gmail.com。已執行單筆冪等補寄：SSM d3db75fd-4cec-4951-8e89-a0193469cf53 Success，notification id=2、SENT、attempts=1，2026-10-23 01:57（台北）SMTP完成。原收件事件、預約所有權、聯絡資料及SMTP帳號均未更動。信內仍是須原會員登入的有效動態票券入口，不內嵌靜態QR；收件人確認待驗。

Vercel準備已補同站/api代理至台北AWS及no-store，前端明確設定VITE_API_BASE_URL=/可啟用同站代理，未設定仍停用。新增代理回歸案例，React76項及建置通過；尚未推送／發布Vercel。GitHub遠端HEAD已核對仍189bc605（舊原型）。


## 雲端Sandbox取消與未請款退款驗收

使用者已確認phys21975@gmail.com收件與QR正常，並要求接續取消驗收；另明確同意將已驗證jessica會員設為kinu_test兩門市ADMIN／退款人員，bootstrap有稽核。測試單KBF5755D43377BCD5B已取消，退款KR39180DA7F027514C1E8E為SUCCEEDED／12300／is_captured=false／attempts=1。唯讀查原始TapPay Record及Trade History：record_status=3、amount=0，action0授權12300成功、action3退回12300成功且is_pending=false；沒有請款紀錄。不是record_status=5，保留供應商真實REFUNDED分類，不改寫成VOIDED。官方Refund API本身處理取消授權／請款：https://docs.tappaysdk.com/tutorial/zh/back.html 。本輪實測可認列「未請款授權的全額取消流程」，不算正式商家交易。

resource_hold=RELEASED、有效實體分配0、booking_ticket token與expires皆清除，取消後票券入口停用。證據SSM65a8512e-6338-4249-95f5-f8615f1a0af8及aws-sandbox-cancellation-evidence-2026-10-23.png。複製SSM表單時編輯器舊內容曾殘留，唯讀查核後又執行一次相同、已授權且冪等的bootstrap；未擴大對象或權限。之後一律新建表單，提交前核對完整指令，避免殘留操作。


## AI啟用追加：2026-10-23

使用者已明確授權啟用AI，取代之前保持TRY_ON_ENABLED=false的決定。SSM `1589a428-1a78-40f8-b9e4-4ecaa4dcfce4` Success：沿用mcp-business-v2映像、六款核准試穿素材、啟用try-on-worker及API能力；沒有migration、改商品、處理付款或修改台北一日遊。

Google使用AWS Workload Identity Federation，僅接受和服EC2專用角色及i-0822339ee16c1a738；專用Google服務帳號的自訂權限只有aiplatform.endpoints.predict與serviceusage.services.use。無金鑰換取短效token及必要權限查核成功；沒有上傳個人ADC、沒有建立永久金鑰、沒有呼叫predict。

新增compose.ai.yaml及COMPOSE_FILE=compose.yaml:compose.ai.yaml；重啟時必須保留此合併設定及runtime素材／google-wif.json／media掛載。worker使用host network取得IMDSv2，不更改主機metadata hop limit或把AWS金鑰放進env。app.env由本機生成獨立media簽章secret（0600），未寫入聊天、公開發布包或Git；不把Google個人登入資料送到Secrets或S3。

AWS公開站使用非人物測試圖驗證：上傳按鈕可按→格式檢查通過→確認生成視窗，剩餘5／已扣0／暫占0；未提交生成，已刪測試圖。私人媒體仍在加密EC2檔案系統，沒有宣稱S3媒體適配或媒體備份／防復活／到期實績已完成。

Nginx補傳輸保護：access log改用不含query、Referer的格式，避免短效圖片token寫入日誌；上傳PUT／OPTIONS只允許既有Vercel來源。SSM 77710039-e213-4459-9272-aa47a02d29a4已通過nginx -t及reload，但立即預檢曾回400；待重載完成後，以SSM f6d0946d-237f-4127-b242-fe20e4a78c1f唯讀重驗回204、allow-origin正確，API AI=true、worker running／restart=0。首次400原因未單獨證實，不隱藏失敗或宣稱全部端到端已通過。

完整證據與尚缺：[AWS AI啟用](../../../kinu-tabi-react/docs/aws-ai-enablement-2026-10-23.md)。本輪Vercel試穿頁另顯示既有載入錯誤，未修改或發布前端；AWS站上傳已驗，Vercel前端仍需獨立排錯。

Vercel AI網址修正已於使用者同意後發布：6ab8cec（只改react/src/pages/TryOn.tsx一處URL解析），Preview 4VkPCBpyXipfaqv2u1fZxoFmHr1m→Production 6HLe5mVfojAXGRqgThdRkBYEv6DJ Ready。原kinu-tabi.vercel.app已實測非人物照片上傳、格式檢查與生成確認，剩餘5／已扣0／暫占0，測試圖已刪，沒有呼叫Google predict。先前Vercel載入錯誤已修正；完整雲端真實生圖與品質驗收仍待做。


## 2026-10-23 12:14 台北照片保護發布

使用者手動上傳約19KB發布包後，主機SHA256比對通過，SSM `15f9cd75-62bf-48b3-9483-d66fb5d87915` 成功。API版本 `KT-20261023-media-retention-v1`，只增加個別媒體持久刪除紀錄／還原重播；每日備份工具已含私有媒體與manifest，本次service為success。app.env與服務能力相同，85個前端檔案總雜湊相同。回復資料在 `/opt/kinu/runtime/media-retention-release/20261023T041410Z`。公開站16次唯讀GET通過；最後新增的 S3 備份逐檔核對已於 13:34 通過（SSM 875091ac-c69b-4bd9-b03b-cb0112c5392a）：雜湊／長度、AES256、到期規則、私有 403、dump 可讀及 timer／service 正常，未重跑發布。本次實際備份照片數為 0，非空照片還原已有獨立人工驗收。完整證據見 `docs/cloud-media-publication-2026-10-23.json` 及 `docs/cloud-media-acceptance-2026-10-23.md`。


### 自訂網域（2026-10-23）

使用者授權後，Cloudflare 主網域由舊主機 43.212.248.6 改成 Vercel 指定的 CNAME，並新增 www；兩筆皆指向 `805735db23355424.vercel-dns-017.com`，僅 DNS／Auto TTL。Vercel 兩網域皆為 Valid Configuration，`www.jessicakylin.com` 連至既有 Production，主網域 308 轉址至 www 並保留路徑／查詢參數。TLS 與 16 項唯讀 API 通過；HTML／JS／CSS 與原 `kinu-tabi.vercel.app` 完全相同，未重新部署或改動前後端程式／環境。登入頁正常載入，未提交會員密碼或重驗登入後操作，未更動 Firebase 授權設定。公開 DNS 已生效；本機舊 NXDOMAIN 快取使兩次初查未發出請求，最後檢查使用已核對的 Vercel edge IP 並保留完整 TLS 驗證。完整證據見 `docs/custom-domain-state-2026-10-23.json`；既有來源備份均未更動。


### 新網域上傳與單張 AI 驗收（2026-10-23 14:49–14:57）

Nginx 上傳端點由固定舊 Vercel Origin 改為精確 allowlist：舊 Vercel、jessicakylin.com、www.jessicakylin.com；其他來源不回允許標頭。主機 guard hashes／設定備份、nginx -t、reload readiness、四來源與 health 檢查通過，85 個前端檔案、API 容器與環境設定相同，沒有重啟 API 或發布前端。SSM c69d6a74-4852-47da-a875-22a3dd62977f；回復資料在 /opt/kinu/runtime/upload-origin-release/20261023T064915Z。

瀏覽器已驗新域女圖、舊域男圖上傳、獨立保存及重整。使用者逐次核准的女模 F2 僅提交一張並成功，結果1122×1402，新舊網址重整可讀、生成圖清單保存至10/30 14:57:01（台北）；used=1、remaining=4、reserved=0。花紋／配色可辨識，姿勢與鞋子變化；不算雙人真人／場景／換帶全面通過。單張官方模型定價US$0.06，實際帳單尚未核對。完整證據見 docs/upload-origin-publication-2026-10-23.json 和 docs/upload-origin-ai-acceptance-2026-10-23.json。
