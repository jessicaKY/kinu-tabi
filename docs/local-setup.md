# 本機設定指南

需要 Git、Node.js 22.12 以上相容版本與 npm，以及可執行 Docker Compose 的環境。後端容器使用 Python 3.13、PostgreSQL 16；使用容器時不需在主機另裝 Python 套件。

以下指令從下載後的程式碼專案執行；單獨下載 README 展示素材不含可啟動的程式。

```sh
git clone https://github.com/jessicaKY/kinu-tabi.git
cd kinu-tabi
```

### 1. 設定本機環境

首次使用時複製範例，不覆蓋既有設定：

```sh
cp -n backend/.env.example backend/.env
cp -n react/.env.example react/.env.local
```

`backend/.env` 的基本設定：

```dotenv
POSTGRES_DB=kinu_tabi
POSTGRES_USER=kinu_tabi
POSTGRES_PASSWORD=replace-with-your-local-password
POSTGRES_PORT=55432
API_PORT=8000
FIREBASE_WEB_API_KEY=
TAPPAY_ENABLED=false
TAPPAY_ENVIRONMENT=sandbox
WEB_BASE_URL=http://127.0.0.1:5173
```

`react/.env.local` 的設定：

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
VITE_FIREBASE_API_KEY=
VITE_FIREBASE_AUTH_DOMAIN=
VITE_FIREBASE_PROJECT_ID=
VITE_FIREBASE_APP_ID=
VITE_TAPPAY_SERVER_TYPE=sandbox
```

填入同一 Firebase 專案的公開 Web 設定。現有 Compose 中的 `FIREBASE_PROJECT_ID` 為固定專案值；若使用自己的 Firebase 專案，須一併調整 Compose 裡的對應設定。會員操作需要有效的 Firebase 設定；留白不會自動啟用示範登入。

### 2. 啟動資料庫與 API

```sh
cd backend
docker compose up -d --wait db
docker compose run --rm --build migrate
```

首次空庫匯入資料前，先確認 `data/seeds/slots.json` 有未來可用日期；目前原始種子時段為 2026-10-21 至 2026-11-19，已過期。既有匯入程式會拒絕全數過期的資料，不能直接把以下指令當成今日可完成的全新安裝。

完成示範時段資料更新後，首次空庫執行：

```sh
docker compose run --rm migrate python -m app.seed_database
docker compose run --rm migrate python -m app.check_database
docker compose up -d --wait --build api hold-expiry payment-reconcile lifecycle-worker
curl --fail http://127.0.0.1:8000/api/health
```

API：`http://127.0.0.1:8000`；互動文件：`http://127.0.0.1:8000/docs`。

### 3. 啟動前端

另開終端機，從專案根目錄執行：

```sh
cd react
npm ci
npm run dev
```

本機網址：`http://127.0.0.1:5173`。若這台電腦的 5173 已由正式站轉址服務使用，請在獨立開發環境執行，不直接停用該服務；更換前端埠時也需同步調整後端 CORS 與 `WEB_BASE_URL`。

### 4. 啟用 Try-on

基本啟動不會自動取得 Google 生成權限。需具備可使用 Try-on 的 Google Cloud 專案、後端 ADC 憑證，以及 `.env.example` 中的 `GOOGLE_CLOUD_PROJECT`、`GOOGLE_CLOUD_LOCATION`、`TRY_ON_MEDIA_SECRET`、`TRY_ON_PUBLIC_BASE_URL` 設定。

將後端 ADC 憑證放在 `backend/data/try-on-private/credentials/google-adc.json` 後，在 `backend/` 執行：

```sh
docker compose -f compose.yaml -f compose.try-on.yaml up -d --build api try-on-worker lifecycle-worker
```

憑證與密鑰只供後端使用，不放進 `VITE_*` 或版本控制。MCP 是獨立服務，需另外設定 MCP 客戶端與服務連線；不會隨 `npm run dev` 自動啟用。

### 5. 啟用 MCP

MCP 是獨立服務，不會隨前端或基本後端啟動。可先連接既有服務體驗功能，或另外設定並啟動自己的 MCP 服務。

- **公開查詢與選款**：使用支援 MCP 的 AI 對話端，設定公開選款連線；不需要會員 token。
- **會員功能**：在對話端使用會員試穿與本人預約草稿，需設定有效的本人 token。官網 AI 試穿使用網站會員登入，不需額外填寫 MCP token。
- **自行啟動服務**：需另行設定 MCP 服務的後端 API、驗證及選款頁網址；客戶端應連到對應服務。單純安裝小幫手套件不會啟動本機 MCP Server。

詳見 [小幫手安裝與使用說明](https://github.com/jessicaKY/kinu-tabi/blob/c4f59d2cfad34748a2c9db43b99032ba9ad859a7/plugin-distribution/README.md) 與 [MCP 服務說明](https://github.com/jessicaKY/kinu-tabi/blob/c4f59d2cfad34748a2c9db43b99032ba9ad859a7/mcp-preview/README.md)。

本人 token 與後端憑證只保存在本機受保護設定，不寫入 README、聊天、前端變數或版本控制。上傳照片與每次生成仍須依流程取得本人確認。
