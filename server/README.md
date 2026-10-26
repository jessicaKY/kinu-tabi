# 伺服器建置與移轉

本分支保存正式前端來源，以及分別核對的 API／四個 worker 來源。GitHub 是程式保存層；會員、訂單、私人照片與密鑰另行保存。本文件的「服務啟動」不代表「既有正式資料已恢復」。

## 新電腦／新伺服器

準備 Git、Python 3.10+、Docker Engine/Desktop 與 Compose 2.30+（支援 `up --wait` 與原樣讀取secret值的 `env_file.format: raw`）。支援 Linux 容器；Windows 使用 WSL2。主機需能連線 Docker Hub 與 PyPI；離線或 registry 不可用時需預先備妥映像，不能只依賴 Git。

```sh
git clone --branch server/current https://github.com/jessicaKY/kinu-tabi.git
cd kinu-tabi
python3 server/manage.py bootstrap
```

首次會建立私人設定、隨機本機密碼、隔離 PostgreSQL、migration、示範目錄及 API。再次執行保留已有設定與資料。任何中途失敗會停止；不會以重設資料庫修復失敗。預設狀態目錄 `server/.runtime`，權限 700、設定檔 600，Git 忽略。可用 `--state-dir /absolute/private/path` 指定獨立磁碟目錄，所有後續指令須使用同一路徑。

```sh
python3 server/manage.py health
curl --fail http://127.0.0.1:8080/api/health
python3 server/manage.py stop
python3 server/manage.py up
```

只綁定 127.0.0.1:8080，不暴露資料庫。非 `/api/` 保留完整路徑與參數，以307導向現行正式網域；符合共用前端規則，沒有建立第二份正式前端。這是後端移轉準備環境，既有官網仍連原 API。新伺服器正式切換需另完成 TLS、來源代理與 DNS、Firebase 授權來源、TapPay 設定、Google 身分及發布鎖流程。前端來源在 `react/`，固定來源 commit 見 `release.json`。

## 私人資料完整移轉

|項目|保存方式|Git pull 是否包含|
|前端、API、workers、migration、依賴|本 Git 分支；實際來源以 source-manifest.json 校驗|包含|
|現行 DB、訂單、會員|既有私人 S3 dump；切換前取得一致性備份|不包含|
|私人上傳與結果照片|與 DB 配對的媒體封存|不包含|
|刪除紀錄|最新 deletion journal，復原前重播|不包含|
|密鑰、簽章secret、SMTP／支付設定|秘密管理系統或獨立加密匯出|不包含|
|Google AWS WIF、Firebase、DNS、TLS與外部白名單|既有帳號設定與移轉清單；搬主機需重新授權|不能由Git自動恢復|
|AI和服／腰帶／場景素材|原主機已核對的素材目錄；以雜湊配對，公開圖不一定等於模型輸入|需另外準備|
|不可變容器映像|原主機／registry或離線image archive；僅來源重建不等於原二進位成品|不包含|

不要把 `.env`、token、會員dump、客戶照片、個人ADC放Git，也不要放在GitHub Release公開附件。新環境要保留原簽章secret（否則舊連結／票券可能無效）；不要讓 init 產生的測試secret取代正式secret。Google WIF綁定舊EC2身分，搬家不會自動沿用權限。

### 本工具建立的伺服器：備份與還原

```sh
python3 server/manage.py backup
# 將輸出資料夾加密複製到另一台電腦／離線硬碟，避免只留同一主機。
python3 server/manage.py --state-dir /private/new-kinu restore \
  --backup /private/backup/20261026T000000Z \
  --journals /private/latest-deletion-journal
```

backup短暫停止本工具自己的寫入服務，取得DB、媒體、刪除紀錄及SHA256；不操作既有 `kinu-tabi-test` stack。備份不含密鑰／AI公開素材，需要另外加密保存。還原只允許新狀態目錄與空白資料庫，先驗雜湊、相同來源manifest、拒絕危險archive路徑，再還原與套用最新刪除紀錄；成功仍不啟動API或workers。新備份不可漏掉最新刪除紀錄，不能使使用者已刪資料復活。

### 現有 AWS 備份

現有 `kinu-test-*.manifest.json`、`.dump`、`.media.tar.gz` 是另一種格式，不可直接丟給上述 restore。按 `MIGRATION.md` 在全新、未對外服務的目標還原，逐檔核對 manifest，補上最新 journals。資料還原會影響會員與交易，正式切換前要確認切換窗口與資料落差，不可覆蓋現行資料庫。

## 後續更新

```sh
git status --short
git pull --ff-only origin server/current
python3 server/manage.py verify
python3 server/manage.py check
```

pull只更新程式，**不自動切換正式服務、不自動跑migration或重新啟動workers**。發布者必須依 `MAINTENANCE.md` 更新此分支，包含來源hash、各程序版本、備份與回復證據；不能只有前端最新、後端留舊。現階段沒有背景自動同步／清理排程。

對既有資料庫升級，先備份並檢查migration相容性；本工具up不自動migration。API、hold-expiry、payment-reconcile、lifecycle-worker、try-on-worker採各自封存來源，不能用最新API一個image直接替代全部worker。建立全套映像：`python3 server/manage.py build --all-roles`。接入正式secret並核准服務啟用後，依compose profiles逐項啟動；搬家演練不啟動會處理舊佇列的worker。

## 容量管理

- Git保存原始碼與小型manifest；不保存DB、媒體、Docker tar。
- 雲端沿用既有一套備份，不為每次文件修改新增Preview、VM或bucket。
- 原成品可用就沿用；來源重建需標成新成品，不為封存重建。
- 私人資料備份另保留獨立加密離線副本；7天保留不是永久歷史備份。
- 清理仍須列出完整ID、影響、回復依據與使用者確認欄。下載完成不等於自動授權刪除雲端資料。

本移轉分支的vercel.json僅停用 `server/current` 與本任務分支的Git自動部署，避免程式保存觸發另一份網站成品；正式分支未修改。官方設定：[Vercel Git configuration](https://vercel.com/docs/project-configuration/git-configuration)。

## MCP服務

現行MCP仍在原Cloud Run；image digest與來源commit記於release.json。另提供 `python3 server/build_mcp.py`，從本分支對應來源新建MCP映像，不依賴舊的私人基底image；不會部署Cloud Run或開公開port。MCP是獨立服務，需要設定 `MCP_API_BASE_URL`、對外HTTPS origin與原會員授權流程，切換前另按發布鎖驗收。此來源重建不是原二進位image備份；MCP完整依賴已固定於 `requirements.mcp.lock`；這份鎖檔來自本次來源重建，並非宣稱與Cloud Run現行image的每個系統套件相同。

## 更新來源清單

在正式主機使用 `server/collect_hashes.py` 唯讀收集image ID、程式SHA256與已安裝套件版本（不讀secret值、不輸出原始碼），回傳約7KB文字後與既有本機／Git歷史逐檔比對。只納入hash完全相符的檔案；找不到就標示缺失，不用「較新」本機檔案代替。此批312個服務檔案參照對應83份去重來源，macOS `._` metadata明確排除，沒有新增S3物件。

本次實測平台：macOS 上的 Linux arm64 Docker。Linux amd64與WSL2尚未在本次環境實機驗證；不得把arm64測試當成所有平台都已通過。
