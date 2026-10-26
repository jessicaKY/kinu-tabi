# 每次發布必須維持可移轉性

1. 讀取最新共用 published.json、任務登記與發布鎖。`server/current` 是移轉來源分支，不是第二個正式部署入口；不強推、不改寫歷史。
2. 固定正式前端commit；從實際運行的API與各worker讀取唯讀來源／依賴hash。主機私有補丁必須納入對應版本，未發布本機候選不得冒充正式來源。
3. 以精確檔案白名單保存來源；禁止環境值、憑證、資料庫、私人媒體與執行日誌進Git。維護 source-manifest.json、source-blobs 與 release.json。變更來源後重新確認依賴鎖檔及可攜建置；未改業務功能沿用證據。
4. 記錄DB schema、最新一致性備份與媒體manifest、最新刪除journal、AI素材hash、秘密位置與身分重建步驟、前版回復對照。備份存在、可下載、已還原演練分別記錄；未知不得填已完成。
5. 在隔離空庫驗新建置／必要遷移與健康；既有資料復原演練必須隔離正式寫入、金流、寄信與生成。只驗本次變更範圍，不重新跑整套業務流程。
6. 取得共用鎖再推送。避免Git推送自動觸發不必要的Vercel建置：發布前核對現有Git整合策略；若本分支會觸發部署，改以不觸發部署的來源tag交付，或先限定分支觸發規則。不得為備份改動正式入口。
7. 推送後從GitHub新clone驗hash與啟動流程；tag保留每次正式對應，不把source push稱為線上發版。正式發版仍由原guard complete及四入口必要驗收決定。
8. Git pull不恢復密鑰、會員、訂單、照片、DNS與外部授權；完整移轉須另通過MIGRATION清單。容量門檻、清理與歷史復原依共用DEPLOYMENT_LIFECYCLE；不得自動刪部署或備份。

跨電腦發布前必須連回唯一發布協調者取得共用鎖；複製一份本機鎖檔不具有跨電腦互斥能力。未實作雲端發布鎖前，不允許兩台離線電腦各自發布。

來源更新工具：將正式主機 collect_hashes.py 的 `KINUHASH1:...` 文字保存成私人本機 inventory.txt，先執行：

```sh
python3 server/sync_sources.py --inventory /private/inventory.txt --command-id ACTUAL_SSM_ID
```

可用多個 `--source-root /path/to/existing/source` 加入已有封存；所有hash完全對應才加 `--write` 更新manifest。缺檔會退出，不能用不同hash頂替。release.json仍需依最新共用已發布狀態填寫，不能自動把本機HEAD當正式版本。
