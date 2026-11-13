# 已上線前端復原索引

正式來源：`29a91e38e6014358c5f2623e94507c2790ba75e4`，發布執行 43518517046。此分支 react/ 保存同一完整來源與 lockfile，只有 vercel.json 額外停用移轉分支自動部署；建置工具位於 tools/github-cd/build_manifest.mjs。

在隔離機器安裝 Node 22，於 react/ 執行 npm ci，再以 GITHUB_SHA=29a91e38e6014358c5f2623e94507c2790ba75e4 npm run build 建置。來源、鎖定依賴與流程已保存；本次沒有再次建置，不保證不同環境可產出逐位元相同成品。需精確正式成品時使用 publication.json 的 GitHub Release archive 並核對 digest。

部署必須另走唯一發布協調與本人最後確認；不得直接從 server/current 發布。前一正式 deployment、成品封存及驗收見 publication.json。後端來源、秘密、資料及隔離還原限制沿用 server/MIGRATION.md；未做新機完整還原演練。本人按 Run 代表上線授權，不代記本人產品驗收。
