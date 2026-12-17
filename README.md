# KINU TABI｜AI 和服體驗預約

---

[![KINU TABI 專案展示](docs/assets/kinu-tabi-demo.gif)](https://jessicaky.github.io/kinu-tabi/)

[開啟高畫質 GIF](https://jessicaky.github.io/kinu-tabi/)

KINU TABI 以「絹與旅」為品牌核心，整合和服方案探索、AI 造型預覽與 MCP 對話選款，並提供東京、京都門市預約，讓旅客輕鬆規劃專屬的和服體驗。

旅客可以直接線上預約，也可以先試穿、收藏或透過 AI 小幫手挑選搭配，再回到網站確認內容。

後台管理提供門市人員註冊以及處理報到、出借歸還及庫存管理。

**[開啟 KINU TABI 官網](https://www.jessicakylin.com/)**

## 功能介紹

---

### 和服體驗預約

選擇門市、方案、日期時段與和服搭配，確認資料後完成預約與付款。

[查看預約畫面](docs/screenshots.md#和服體驗預約)

### Try-on 虛擬試穿

上傳照片、挑選和服與腰帶，透過 Google AI 預覽自己的和服造型。生成結果僅供造型參考。

[查看試穿操作畫面](docs/screenshots.md#try-on-虛擬試穿)

### MCP 對話選款

在支援 MCP 的 AI 對話端提出需求，開啟介面逐人挑選和服與腰帶，確認後將搭配送回對話，繼續安排預約。選款不代表預約成立。

<a href="docs/assets/mcp-picker.png"><img src="docs/assets/mcp-picker.png" alt="旅客選款與搭配摘要" width="560"></a>

[查看完整對話選款畫面](docs/screenshots.md#mcp-對話選款)

### 門市後台與庫存管理

門市人員可依權限查詢預約、記錄報到、核銷票券，並處理商品出借、歸還及整備。庫存畫面區分當日可預約、出借中、清潔中與維修中，支援查看紀錄及整備處理。

<a href="docs/assets/store-inventory.png"><img src="docs/assets/store-inventory.png" alt="門市後台與庫存管理" width="560"></a>

後台另提供付款與退款處理、財務紀錄等操作。管理功能需要對應的員工權限，不能以一般會員身分操作。

## 技術與架構

網站與 MCP 服務透過 FastAPI 查詢商品與預約資料。AI 試穿由背景工作程式呼叫 Google Vertex AI，並將任務狀態寫回 PostgreSQL。

[![KINU TABI 系統架構圖，顯示網站、MCP、API、資料庫與 AI 試穿服務的連線關係](docs/assets/system-architecture-preview.webp)](docs/assets/system-architecture.png)

[查看高清原圖（PNG，12.4 MB）](docs/assets/system-architecture.png)

| 技術 | 用途 |
|---|---|
| React、TypeScript、Vite、Tailwind CSS | 網站介面與前端建置 |
| Python、FastAPI | 後端 API 與業務邏輯 |
| PostgreSQL、SQLAlchemy、Alembic | 資料儲存與結構管理 |
| Firebase Authentication | 會員登入與驗證 |
| Google Vertex AI Try-on | AI 和服試穿 |
| MCP、Python MCP SDK | 對話工具與互動選款 |
| Docker Compose | 本機服務啟動 |
| GitHub Actions | CI 檢查與發布流程 |
| Vercel、AWS、Google Cloud Run、Cloudflare | 前端託管、後端與 MCP 部署、網域管理 |

## 安裝與啟動

環境需求：Git、Node.js 22.12 以上相容版本、Docker 與 Docker Compose。

**下載專案**

```sh
git clone https://github.com/jessicaKY/kinu-tabi.git
cd kinu-tabi
```

首次啟動先依 [本機設定指南](docs/local-setup.md) 完成環境變數與資料庫初始化。

**啟動後端**

```sh
cd backend
docker compose up -d --wait --build \
  db api hold-expiry payment-reconcile lifecycle-worker
```

**啟動前端**（另開終端機，從專案根目錄執行）

```sh
cd react
npm ci
npm run dev
```

- [本機網站](http://127.0.0.1:5173)
- [本機 API 文件](http://127.0.0.1:8000/docs)

### 選用：啟用 AI 試穿與 MCP

- **AI 試穿**：設定 Google Cloud 專案、後端憑證與媒體儲存，並啟動試穿 worker。詳見 [AI 試穿設定](docs/local-setup.md#4-啟用-try-on)。
- **MCP**：另外設定 AI 對話端與 MCP 服務連線。公開選款不需會員 token；會員試穿與草稿功能需本人 token。詳見 [MCP 設定](docs/local-setup.md#5-啟用-mcp)。

## 使用方式

- **線上預約**：選擇門市、方案、日期時段與搭配，回到網站確認預約內容。
- **AI 試穿**：登入會員、上傳照片並選擇搭配，確認後產生造型預覽。
- **MCP 選款**：完成小幫手設定後，在支援 MCP 的對話端輸入需求，例如：

> 幫我查京都的和服方案。  
> 我們有兩位旅客，想看圖挑選和服與腰帶。

- **門市後台**：具備員工權限的人員登入後，可處理報到、出借、歸還及庫存整備。

## 實測紀錄與檢查

以下為既有驗收紀錄；結果對應各紀錄中的版本與範圍。

| 項目 | 測試環境 | 結果與紀錄 |
|---|---|---|
| 前端測試與建置 | 本機 Node.js 24 | 測試及建置通過，見 [測試紀錄](docs/testing.md#既有實測紀錄) |
| 後端與 MCP | Python 3.13、隔離測試環境 | 測試通過，範圍與限制見 [測試紀錄](docs/testing.md#既有實測紀錄) |
| Wireframe | Chrome 桌機與 390 px 手機寬度 | 58 個畫面／狀態完成檢查，見 [驗證紀錄](docs/wireframe-review.md#本次實際驗證) |

### 檢查指令

先依 [測試指南](docs/testing.md#準備檢查環境) 準備環境，再從程式碼專案根目錄執行。

| 檢查項目 | 指令 |
|---|---|
| 前端測試與建置 | `python3 tools/ci/run_frontend.py` |
| 後端測試與預約契約 | `.venv-ci-backend/bin/python tools/ci/run_python.py backend` |
| MCP 測試 | `.venv-ci-mcp/bin/python tools/ci/run_python.py mcp` |

跨服務契約檢查另需指定 Docker 映像與 Colima，詳見 [契約檢查指令](docs/testing.md#跨服務契約檢查)。

## 專案結構

```text
react/                React 網站與前端測試
backend/              FastAPI、資料庫遷移、背景服務與後端測試
mcp-preview/          MCP 服務、公開選款介面與選擇回傳
plugins/              AI 小幫手技能、工具腳本與 MCP 設定
plugin-distribution/  AI 小幫手安裝套件與使用說明
web/                  原始靜態網站原型與素材
docs/                 README 展示素材與 CI 文件
tools/                契約檢查、CI 與發布工具
release/              版本基準、套件建置與回復工具
ops/                  協作、任務與發布流程文件
```

## 相關文件

| 文件 | 內容 |
|---|---|
| [完整操作畫面](docs/screenshots.md) | 預約、Try-on 與 MCP 截圖 |
| [Wireframe](https://htmlpreview.github.io/?https://github.com/jessicaKY/kinu-tabi/blob/fbacfe4b3c602445638a5f55458e960e58b16663/docs/wireframes/index.html) | 網站互動線框稿（線上預覽） |
| [系統架構圖與原始檔](docs/diagrams/system-architecture.md) | 高清架構圖與可編輯 Draw.io 檔案 |
| [操作分工與發布](docs/diagrams/operations-release.md) | 助手、本人確認與系統自動執行 |
| [CI/CD 流程](docs/diagrams/ci-cd.md) | 正常發布與異常恢復 |
| [Components](docs/diagrams/components.md) | 功能組件架構 |
| [API 文件](https://github.com/jessicaKY/kinu-tabi/blob/308bb8d23f38d7f04123a9cc9f7bb858d97fcdb7/backend/API.md) | 後端介面 |
| [MCP 工具文件](https://github.com/jessicaKY/kinu-tabi/blob/308bb8d23f38d7f04123a9cc9f7bb858d97fcdb7/tools/contracts/mcp-tools.json) | 工具契約 |
| [MCP 選款流程](https://github.com/jessicaKY/kinu-tabi/blob/308bb8d23f38d7f04123a9cc9f7bb858d97fcdb7/mcp-preview/README.md) | 選款與回傳流程 |
| [本機設定](docs/local-setup.md) | 環境設定與啟動說明 |
| [測試與檢查](docs/testing.md) | 實測紀錄、環境需求與檢查指令 |
