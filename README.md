# KINU TABI｜AI 和服風格預覽＋門市預約

[![KINU TABI 18 秒品牌動畫](docs/demo.gif)](https://www.jessicakylin.com/)

KINU TABI 是以東京、京都和服體驗為主題的作品專案，整合線上預約、Google AI 虛擬試穿、造型收藏與 MCP 對話選款，並提供門市人員處理報到、出借歸還及庫存的後台。

旅客可以直接預約，也可以先試穿、收藏或透過 AI 小幫手挑選搭配，再回到網站確認內容。

**[開啟 KINU TABI 官網](https://www.jessicakylin.com/)**

> 本專案為虛構和服租借服務與教學展示。付款整合以 TapPay Sandbox 測試流程為範圍，不代表正式收款已開放；AI 圖片僅供造型參考。

## 功能介紹

### 六步和服預約

從門市與方案開始，依序完成每位旅客的搭配與預約資料。每筆支援 1～3 人，日期與時段採日本時間。

1. **門市與人數**：選擇東京淺草或京都祇園門市、方案與旅客角色。
2. **日期時段**：查詢可預約日期、到店時間與剩餘名額。
3. **逐人搭配**：每位旅客各選一套和服，女生可選腰帶，男生無可選配件。
4. **攝影加值**：選擇攝影選項，依方案與加購內容計價。
5. **聯絡資料**：填寫姓名、Email 與含國碼電話。
6. **摘要確認**：檢查搭配、聯絡資料與取消政策，再取得後端報價並接續付款。

![六步預約的摘要確認畫面](docs/readme/booking.webp)

後端負責台幣報價、門市當日商品庫存及時段名額檢查。登入並完成信箱驗證後，可暫留資源 10 分鐘；草稿、摘要與報價本身不代表預約成立。付款結果由後端查核，介面區分待付款、已授權與已請款等狀態。

### Google AI 虛擬試穿

會員上傳照片並同意處理後，選擇和服、確認生成，即可查看自己的和服造型。背景 worker 處理 Google Try-on 任務，網站顯示進度與結果；多人預約中的照片與結果各自獨立。

![虛擬試穿：示範原圖與同一次生成結果](docs/readme/virtual-try-on.webp)

上圖沿用既有展示素材，呈現示範原圖與同一次生成結果，並非本次重新生成。會員可在「我的生成圖」查看與管理結果，也可保存搭配供後續預約。

### MCP 對話選款

在支援 MCP 的 AI 對話端說明門市、人數與偏好，由助手開啟選款介面，逐人挑選和服及適用腰帶。

![MCP 選款介面：三款和服與女生腰帶選擇](docs/readme/mcp-selection.webp)

本人按下確認後，系統將搭配送回原對話；助手收到結果後，接續詢問尚缺的預約資料，再引導回網站確認與付款。

![確認搭配後，原對話收到所選和服與腰帶](docs/readme/mcp-confirmation.webp)

公開查詢與選款不需會員 token，也不保留庫存。會員草稿與本人試穿另需會員連線；內嵌選款或另開選款頁，取決於對話端的支援方式。安裝方式見 [AI 小幫手使用說明](plugin-distribution/README.md)。

### 會員中心與造型收藏

| 功能 | 已實作內容 |
| --- | --- |
| 會員登入 | Firebase 登入、Email 驗證與密碼重設 |
| 造型收藏 | 保存搭配、比較 2～3 份收藏，將選定造型帶入預約 |
| 我的預約 | 查看預約詳情、付款與退款狀態，封存及還原預約紀錄 |
| 到店票券 | 動態 QR Code 與 6 位數核銷碼，由指定門市驗證及一次核銷 |
| 取消預約 | 先查詢預估退款，確認後送出取消；實際退款狀態由後端查核 |
| 生成圖管理 | 查看本人生成結果與刪除圖片 |

收藏不保留庫存；帶入預約時會重新確認可用性與報價。取消申請送出，也不代表退款已完成。

### 門市後台與庫存管理

門市人員可依權限查詢預約、記錄報到、核銷票券，並處理商品出借、歸還及整備。庫存畫面區分當日可預約、出借中、清潔中與維修中，支援查看紀錄及整備處理。

<img src="docs/readme/admin-inventory.webp" alt="門市後台手機畫面：和服庫存、整備處理與紀錄" width="360">

後台另提供付款與退款處理、財務紀錄等操作。管理功能需要對應的員工權限，不能以一般會員身分操作。

## 使用技術

| 層級 | 技術與用途 |
| --- | --- |
| 前端 | React 19、TypeScript、React Router 7、Vite 7 |
| 介面 | Tailwind CSS 4、Lucide 圖示、桌機與手機響應式排版 |
| 後端 | Python 3.13、FastAPI、Uvicorn |
| 資料庫 | PostgreSQL 16、SQLAlchemy、Alembic migrations |
| 身分驗證 | Firebase Authentication；後端驗證會員身分及員工權限 |
| AI 試穿 | Google Vertex AI Try-on、私有圖片儲存與背景 worker |
| 對話整合 | Python MCP 服務、互動選款頁與選擇回傳 |
| 付款 | TapPay Sandbox；後端查核交易與退款狀態 |
| 開發與驗證 | Docker Compose、Vitest、Python 測試、GitHub Actions |
| 部署 | Vercel 託管前端、AWS 提供 API 與 workers、Cloud Run 提供公開 MCP；Cloudflare 管理網域與 DNS |

前端透過 API 取得目錄、報價與會員資料；PostgreSQL 保存業務資料。Try-on 由使用者確認後建立任務，再交給 worker 執行；MCP 選款則由助手啟動、本人確認，再將選擇送回對話。

## 本機啟動

以下從儲存庫根目錄執行。需要 Git、Node.js 22.12 以上相容版本、npm，以及已啟動的 Docker Engine 與 Docker Compose。後端使用容器內的 Python，不需另外在主機安裝 Python 套件。

```sh
git clone https://github.com/jessicaKY/kinu-tabi.git
cd kinu-tabi
```

儲存庫若為私人，需先取得存取權。

### 1. 設定環境變數

首次建立設定，不覆蓋既有檔案：

```sh
cp -n backend/.env.example backend/.env
cp -n react/.env.example react/.env.local
```

- `backend/.env`：設定 `POSTGRES_PASSWORD` 與 `FIREBASE_WEB_API_KEY`；本機付款預設維持 `TAPPAY_ENABLED=false`。
- `react/.env.local`：設定 `VITE_API_BASE_URL=http://127.0.0.1:8000`，並填入 Firebase Web 的 API key、auth domain、project ID 與 app ID。
- 前後端須使用同一 Firebase 專案。現有 `backend/compose.yaml` 的 `FIREBASE_PROJECT_ID` 為固定值；改用自己的專案時，需一併調整該檔對應設定。

會員功能需要有效的 Firebase 設定。付款、寄信與 AI 試穿各自需要外部服務設定，不會因前端啟動就自動啟用。密鑰、ADC 憑證與會員 token 不可放入 `VITE_*` 或版本控制。

### 2. 啟動資料庫與 API

```sh
cd backend
docker compose up -d --wait db
docker compose run --rm --build migrate
```

**首次空庫匯入前，先準備有效的本機時段資料。** 儲存庫中的 `data/seeds/slots.json` 是固定的 2026-10-21 至 2026-11-19 時段，已過期；匯入程式會拒絕全數過期的資料。先更新示範日期與對應 ID，保留合法的門市、時段及容量，再執行以下指令。既有資料庫不需重新匯入。

```sh
docker compose run --rm migrate python -m app.seed_database
docker compose run --rm migrate python -m app.check_database
docker compose up -d --wait --build api hold-expiry payment-reconcile lifecycle-worker
curl --fail http://127.0.0.1:8000/api/health
```

API 位於 `http://127.0.0.1:8000`；互動 API 文件位於 `http://127.0.0.1:8000/docs`。背景服務分別處理保留到期、付款查核與資料生命週期。

### 3. 啟動前端

另開終端機，從儲存庫根目錄執行：

```sh
cd react
npm ci
npm run dev -- --port 5173 --strictPort
```

開啟 `http://127.0.0.1:5173`。若 5173 已供既有服務使用，請使用獨立開發環境；更換埠號時，也需同步調整後端 CORS 與 `WEB_BASE_URL`。

前端測試與建置：

```sh
npm test
npm run build
```

### 4. 選用：啟用 AI 試穿與 MCP

AI 試穿需具備 Google Cloud Try-on 權限、ADC 憑證與已配對的和服素材。依 [試穿實作文件](backend/docs/try-on-implementation.md) 準備 `backend/data/try-on-assets/`，將 ADC 放在 `backend/data/try-on-private/credentials/google-adc.json`，並設定 `backend/.env` 中的 `GOOGLE_CLOUD_PROJECT`、`GOOGLE_CLOUD_LOCATION`、`TRY_ON_MEDIA_SECRET` 與 `TRY_ON_PUBLIC_BASE_URL`。

在 `backend/` 執行：

```sh
docker compose -f compose.yaml -f compose.try-on.yaml up -d --build api try-on-worker lifecycle-worker
```

單純 clone 不包含私有憑證與完整試穿素材；只有空資料庫與前端時，不能直接完成真實試穿。若要透過對話使用現有 MCP 服務，依 [AI 小幫手使用說明](plugin-distribution/README.md) 設定客戶端；自行維護服務則參閱 [MCP 服務說明](mcp-preview/README.md)。

> 本次整理核對了程式碼、設定與既有實測紀錄，未重跑付款或 AI 生成，也未重新驗證全新空環境的完整安裝。

## 專案結構

```text
react/                React 網站與前端測試
backend/              FastAPI、資料庫遷移、背景服務與後端測試
mcp-preview/          MCP 公開選款與回傳服務
plugin-distribution/  AI 小幫手安裝套件與使用說明
web/                  原始網站原型與素材
docs/                 README 展示素材與 CI 文件
tools/                契約檢查、CI 與發布工具
release/              版本基準與回復工具
ops/                  協作、任務與發布流程文件
```

## 相關文件

| 文件 | 內容 |
| --- | --- |
| [API 契約](backend/API.md) | 查詢、報價、保留、預約及會員 API |
| [資料庫與種子資料](backend/data/seeds/README.md) | 示範資料格式、關聯與匯入規則 |
| [資料庫 migrations](backend/migrations/versions/) | 實際資料結構與版本遷移 |
| [Google 試穿實作](backend/docs/try-on-implementation.md) | 照片處理、任務、worker 與驗證紀錄 |
| [會員 MCP 試穿實作](backend/docs/mcp-try-on-implementation.md) | 會員工具、認證與試穿整合 |
| [AI 小幫手使用說明](plugin-distribution/README.md) | 公開選款與會員功能安裝方式 |
| [MCP 選款服務](mcp-preview/README.md) | 選款工作階段、確認回傳與部署設定 |
| [跨服務契約檢查](tools/contracts/README.md) | 前端、後端與 MCP 的契約驗證 |
| [CI 說明](docs/ci.md) | 測試分流、隔離執行與已知覆蓋缺口 |
| [前端發布流程](tools/github-cd/README.md) | 成品準備、正式發布與驗收機制 |
| [服務發布流程](tools/github-services/README.md) | API、workers 與 MCP 的發布機制 |

部分技術文件保留開發當時的驗收紀錄與限制，閱讀時請留意日期；歷史版本的「待完成」不等於目前功能狀態。本頁功能介紹以本次核對的實作與既有完成紀錄為依據。
