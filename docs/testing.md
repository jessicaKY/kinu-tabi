# 實測紀錄與檢查指令

## 既有實測紀錄

以下整理既有文件中的結果，對應各紀錄記載的版本；不是本次重新執行測試的結果。

| 項目 | 環境與範圍 | 既有結果 | 來源 |
|---|---|---|---|
| 前端 | 本機 Node 24；Vitest、TypeScript 與 Vite 建置 | 修正測試預期後，170 項測試及建置通過 | [CI 紀錄](https://github.com/jessicaKY/kinu-tabi/blob/c4f59d2cfad34748a2c9db43b99032ba9ad859a7/docs/ci.md#portability-fixes-and-evidence) |
| 後端 | Python 3.13；隔離測試環境與替身服務 | 初始紀錄 78 項通過；不是完整後端或正式 worker 覆蓋率 | [CI 紀錄](https://github.com/jessicaKY/kinu-tabi/blob/c4f59d2cfad34748a2c9db43b99032ba9ad859a7/docs/ci.md#portability-fixes-and-evidence) |
| MCP | Python 3.13；獨立環境、MockTransport 與 ASGI | 16 項測試通過 | [CI 紀錄](https://github.com/jessicaKY/kinu-tabi/blob/c4f59d2cfad34748a2c9db43b99032ba9ad859a7/docs/ci.md#portability-fixes-and-evidence) |
| Wireframe | Chrome；桌機與 390 px 手機寬度 | 58 個畫面／狀態完成切換與版面檢查 | [逐頁驗證紀錄](wireframe-review.md#本次實際驗證) |

CI 文件包含開發期間不同階段的紀錄；其中早期的發布啟用與權限描述不作為目前部署狀態的依據。現有發布設計見 [CI/CD 流程](diagrams/ci-cd.md)。

## 測試範圍與限制

- 單元測試使用替身服務，不等於實際 Firebase 登入、金流、Google AI 生成或完整網站旅程已通過。
- `test_scene_backgrounds.py` 在目前 CI 清單中列為延後處理，不計為通過。
- Wireframe 是介面文件，測試不會提交預約、付款或生成任務；390 px 是瀏覽器寬度模擬，不是實體手機驗收。
- 歷史測試數量不代表目前版本的總數；新版本以實際執行輸出為準。本文件不宣稱所有作業系統均已驗證。
- 全新本機環境的種子資料與啟動前提見 [本機設定指南](local-setup.md)。

## 準備檢查環境

從程式碼儲存庫根目錄執行。以下沿用 CI 的 Node.js 24 與 Python 3.13；此 README 展示資料夾本身不含程式碼。

前端 CI 入口會拒絕已有本機 Vite 環境變數檔或共用 `node_modules` 軟連結的目錄。請使用乾淨的程式碼副本，不刪除既有開發環境設定來通過檢查。

後端與 MCP 使用不同的虛擬環境：

```sh
python3.13 -m venv .venv-ci-backend
.venv-ci-backend/bin/python -m pip install --require-hashes -r tools/ci/requirements-backend.lock

python3.13 -m venv .venv-ci-mcp
.venv-ci-mcp/bin/python -m pip install --require-hashes -r tools/ci/requirements-mcp.lock
```

這裡使用 macOS／Linux 的環境路徑寫法；不將它標為已驗證的 Windows 指令。

## 前端測試與建置

```sh
python3 tools/ci/run_frontend.py
```

此入口依鎖定檔安裝套件，接著執行 `npm test` 與 `npm run build`，包含路由模組檢查、TypeScript 與 Vite 建置。

## 後端與 MCP 測試

```sh
.venv-ci-backend/bin/python tools/ci/run_python.py backend --check-isolation
.venv-ci-backend/bin/python tools/ci/run_python.py backend

.venv-ci-mcp/bin/python tools/ci/run_python.py mcp --check-isolation
.venv-ci-mcp/bin/python tools/ci/run_python.py mcp
```

使用現有的測試清單與隔離入口，不會執行 `verify_*.py` 的實際服務整合操作。後端入口包含預約 OpenAPI 契約測試。

## 跨服務契約檢查

這是另外的 macOS／Colima 本機整合檢查，需 Node.js 24、可用的本機 Docker Unix socket，以及來源文件指定的三個既有映像：`postgres:16-bookworm`、`kinu-portable:25bd844c4a5915b4-api`、`kinu-portable-mcp:b9a16757afdd4ec6`。

完成上述前提後執行：

```sh
python3 tools/contracts/run.py --context colima
```

缺少指定映像時會停止；不把此指令視為全新環境可立即執行的通用測試。此檢查會建立及清理專屬測試容器與資料庫，範圍詳見 [契約檢查說明](https://github.com/jessicaKY/kinu-tabi/blob/c4f59d2cfad34748a2c9db43b99032ba9ad859a7/tools/contracts/README.md)。

## CI 政策檢查

```sh
python3 -m unittest discover -s tools/ci/tests -v
```

[回到 README](../README.md)
