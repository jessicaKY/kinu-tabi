# Phase 2A 本機契約驗證

在 macOS 的本機 Docker context 與 Node 24 執行。從 repository 根目錄執行：

```sh
python3 tools/contracts/run.py --context colima --node /path/to/node24
```

若 Node 24 已在 PATH，可省略 `--node`。Docker 必須使用本機 Unix socket，並預先有 `postgres:16-bookworm`、`kinu-portable:25bd844c4a5915b4-api`、`kinu-portable-mcp:b9a16757afdd4ec6`。後兩個映像提供測試依賴，實際受測應用與資料取自工作樹的 Git 追蹤檔。runner 先將 tag 解析成 image ID，整輪以固定 ID 執行並在結尾輸出。缺少映像就停止；這個本機測試不需要 registry 登入或雲端資源。

## 契約與更新

`booking-openapi.json` 保存 FastAPI 的草稿、報價、保留、下單四個 POST 操作與其 Pydantic 請求模型。`mcp-tools.json` 保存公開與會員介面的工具名稱、輸入／輸出 schema（如有）與操作註記。正常模式會與服務實際輸出比較，不同就以失敗結束。相容性變更確定後才執行同一指令加 `--record`，逐項審查兩份 JSON 的 Git 差異再提交。JSON 鍵序不影響比對。

React 檢查直接呼叫網站使用的 `validateQuote`，輸入為本輪 FastAPI 經 HTTP 序列化的報價及測試時鐘。把回應的 `quoteToken` 改成 `quote_token` 必須被拒絕。FastAPI 端將請求的 `draftId` 改成 `draft_id` 須回 422 並指出欄位。MCP 呼叫 `get_inventory` 時將 `store_id` 改為 `storeId` 須回工具錯誤。這三個案例分別覆蓋回應消費端、HTTP 請求及 MCP 工具參數。

## 隔離方式

每次建立獨立 PostgreSQL 16 容器與專屬 socket volume，PGDATA 在 tmpfs。確認資料庫名稱、Unix socket 連線和空 schema 後才執行 Alembic migration。容器採 `--network none`，不發佈 port；API 與 MCP 容器的程式碼唯讀，執行環境以 `env -i` 重建。資料來自 Git 追蹤的示範商品、門市與時段，再配上合成會員及測試訂單。FastAPI lifespan 的排程初始化和資料維護限定於本輪 DB 和暫存路徑。成員驗證、銀行及 SMTP 採替身。Node 僅執行暫存區裡的 consumer，受 Node 檔案權限與 macOS 禁用網路規則限制。

MCP 使用實際的組合與工具端點。會員 ping 使用替身；呼叫上游門市 API 時，以記憶體 transport 重播本輪 FastAPI 的實際目錄回應，再核對 MCP 結構化輸出。這條測試驗證介面邊界，不涵蓋線上 OAuth、跨機網路或瀏覽器旅程。正常結束或測試失敗時均清除本輪測試容器、資料庫及 socket volume。

## 覆蓋範圍

| 功能 | 本輪實際覆蓋 | 保留缺口 |
|---|---|---|
| 會員 | 合成身份讀取資料、無憑證 401、未驗證信箱 403，以及錯誤格式 | 外部登入及真實會員 |
| 商品 | 匯入示範目錄，門市資料經 FastAPI 到 MCP，造型圖與價格經收藏讀回 | 正式圖片可用性、頁面呈現 |
| 收藏 | 建立與讀回、他人存取拒絕、預約取消後仍可讀 | 完整網站操作 |
| 庫存 | 同一暫留重試、分配、歸還清潔、當日可用數量 | 跨服務高併發 |
| 預約 | 草稿、報價、保留、預約、報到、憑證核銷與重複核銷拒絕 | 手機或瀏覽器端到端 |
| 試穿 | 關閉功能時路由 404；以測試替身開啟功能後，驗證照片處理同意及 session 寫入／查詢 | 圖片上傳、生成 worker 與模型輸出 |
| 訂單 | 訂單明細、取消報價與狀態、他人憑證拒絕 | 線上訂單或歷史資料 |
| 付款 | 模擬銀行授權與沖正、狀態與金額、避免重複付款 | 真實金流、3DS、銀行回呼 |

本階段成本範圍為本機已有的資源，雲端支出上限 US$0。執行入口為本機指令，沒有加入定時排程或 GitHub Actions。
