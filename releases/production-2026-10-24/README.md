# 2026-10-24 正式網站紀錄點（庫存改版前）

此紀錄點保存 https://www.jessicakylin.com 當時正在使用的版本，供 GitHub 比較與回復。它是當時版本的紀錄，不代表使用者已接受所有後台設計。

## 兩個明確的版本標記

- `frontend-production-2026-10-24`：直接指向正式前端 commit `fa49653e52542974bc20611a5dce180fdeb1f1f6`。
- `production-2026-10-24`：以前述 commit 為父版本，只新增後端來源、忽略規則和本發布文件。`react/`、`web/`、plugins 與原正式 commit 完全相同。這個補齊版控的 commit 本身沒有重新部署。
- 未完成的庫存修改 `1482681` 不在本紀錄點中。本紀錄點後台仍是庫存改版前的正式畫面。

## 在 GitHub 找畫面修改紀錄

- [正式前端全部歷史](https://github.com/jessicaKY/kinu-tabi/commits/frontend-production-2026-10-24/)
- [後台頁面修改歷史](https://github.com/jessicaKY/kinu-tabi/commits/frontend-production-2026-10-24/react/src/pages/Admin.tsx)
- [庫存摘要與門市元件歷史](https://github.com/jessicaKY/kinu-tabi/commits/frontend-production-2026-10-24/react/src/components/StoreOperations.tsx)
- [後台共用外框與按鈕歷史](https://github.com/jessicaKY/kinu-tabi/commits/frontend-production-2026-10-24/react/src/components/ui.tsx)
- [最初 React 匯入版本 d15dbb6](https://github.com/jessicaKY/kinu-tabi/commit/d15dbb6)
- [目前正式後台最近一次修改 6bc2206](https://github.com/jessicaKY/kinu-tabi/commit/6bc2206aa1ea2bc5a6806b00eeb95b6bafbfe393)

點選歷史 commit 可看逐行差異，再以 Browse files 看當時完整檔案。GitHub 原始碼不是網站預覽；要看當時畫面，需由該版本建立隔離預覽。不要以歷史版本名稱推定它已符合 v75 所有視覺要求。

## 已部署版本

| 層級 | 版本與部署 |
|---|---|
| 正式入口 | https://www.jessicakylin.com |
| 前端 commit | `fa49653e52542974bc20611a5dce180fdeb1f1f6` |
| Vercel deployment | `6rKnzzxKzeQE1gxob7tz2oBCBhi2` |
| 正式發布分支 | `deploy/react-20261023` |
| API、付款對帳、生命週期工作服務 | `kinu-tabi-release:KT-20261024-same-day-v1` |
| AI 工作服務 | `kinu-tabi-release:KT-20261023-image-edits-v1` |
| 暫留到期工作服務 | `kinu-tabi-release:KT-20261023-mcp-business-v2` |
| DB migration head | `0019_image_edits` |
| AWS 區域／主機 | `ap-east-2` / `i-0822339ee16c1a738` |

Cloudflare 管理網域與 DNS，前端由 Vercel 託管。`kinu-tabi.vercel.app` 共用正式部署；AWS 非 API 路徑及本機 5173 以 307 保留網址路徑與參數導向正式網域。AWS `/api/` 保留既有後端。

`frontend-manifest.json` 是原正式部署的成品雜湊；`backend-live.json` 是本次唯讀取得的來源雜湊及實際 image ID；`backend-deployment.json` 是先前正式部署的成功紀錄。`backend/` 保存 API image 對應原始碼，AI 與暫留到期服務使用較早 image，尚未完整匯入其獨立來源快照，回復須使用上述既有 image；不得把 API 來源誤認為全部 worker 的精確版本。

## 回復方式

先保留當前版本及工作內容，並遵守共享專案的單一發布鎖。選版本、建立預覽和比較檔案本身不會回復正式站。

### 只檢視／修改歷史前端

```sh
git fetch origin --tags
git switch -c review/production-20261024 frontend-production-2026-10-24
```

若只修後台外觀，從現行正式分支建立 feature branch，比較上述歷史，挑選經使用者確認的檔案差異；避免整站退回時一併退掉後續付款、核銷或載入修正。

### 將前端恢復到這個紀錄點

取得共用發布鎖後，在 Vercel 選取既有 deployment `6rKnzzxKzeQE1gxob7tz2oBCBhi2`，確認 source commit，再使用正式的 Promote/Rollback 操作恢復正式 aliases。優先沿用保留的部署。若 Vercel 必須重建，記錄新 deployment ID 與實際建置次數，重新核對成品。

驗證正式網域、Vercel alias、AWS 非 API 307、5173 307，以及 API 健康、受影響路由與同成品雜湊。完成共享 guard 紀錄後才能宣告正式回復完成。不要重新複製 AWS 前端或更換 5173 成品。

前一個前端部署為 `8htdefKY9hKE24LLumyCf4N248bz`，source commit `430de6b126bfa843663cbde0a9fb20872379ca9d`；那是更早的版本，不等於本紀錄點。

### 將後端恢復到這個紀錄點

用 `backend-live.json`／背景服務清單核對要恢復的 image tag 與不可變 image ID。只在 image 仍存在、當前 DB schema 與該程式相容、環境和來源 guard 已核對時，持同一發布鎖調整對應 Compose service 的 image，再重建受影響容器。保留各服務自己的 image，不能將所有 worker 一律換成 API image。

若需退回本次紀錄點之前的 same-day 更新，先前保存的主機回復資料夾為：
`/opt/kinu/runtime/same-day-release/20261023T193216Z`。
其中 `.env` 私有備份對應 API/付款服務前版 `KT-20261024-admin-archive-v1`，生命週期 worker 原版是 `KT-20261023-mcp-business-v2`，需沿用該回復資料夾的 `rollback-worker.yaml`；不得只還原一個全域版本變數後假設所有服務均回復。

本 Release 沒有上傳 Docker image 二進位、資料庫備份、會員上傳檔或私密環境檔。Git 來源回復不會回復資料庫或媒體；不能用刪資料／降 migration 代替程式回復。本次只保存版本，沒有執行任何回復或重新部署。
