# 現行AWS服務搬家檢查表

每次另開批次記錄；本表是流程，不是已驗收證據。先取得最新published狀態；不可根據舊部署說明直接執行固定IP／舊版本命令。

- [ ] 記錄前端SHA、各服務image ID/digest、source-manifest、schema與啟動命令。
- [ ] 記錄實際私有設定欄位與秘密來源，獨立加密保存；不輸出值。列Firebase、Google WIF／服務帳號、TapPay IP／網域、SMTP、TLS續期與DNS設定。
- [ ] 核對最新S3 backup timestamp、dump/media manifest SHA256與可下載權限；不是只看timer enabled。
- [ ] 取得最新帳號與媒體刪除journal；與切換時刻同步。
- [ ] 核對AI素材與場景manifest、全部素材hash；不要拿公開預覽圖片代替模型輸入。
- [ ] 在全新、未對外服務的DB還原；原DB不覆蓋、不刪。只啟動工具容器，不啟動API與workers。
- [ ] 用PostgreSQL16的pg_restore讀custom-format dump；DB角色／權限與RDS verify-full CA另行建立。不將原master帳號作日常服務帳號。
- [ ] 驗media archive路徑，拒絕絕對路徑、`..`、symlink；核對manifest再解到新media根目錄。
- [ ] 套用最新 `app.retention.apply_deletions`；確認已刪會員／媒體不可讀、過期結果仍受原策略保護。
- [ ] 停用支付、SMTP、AI及MCP寫入；避免恢復舊worker佇列後重送交易、信件或生成。
- [ ] API健康與schema、受影響路由／媒體授權最小檢查；既有未改邏輯沿用測試證據。
- [ ] 確定停寫窗口、最後增量備份、資料落差與回復點；舊主機保留直到切換成功。
- [ ] 依共用鎖與guard流程更新Vercel `/api`上游／必要DNS／TLS，不另建多份前端。
- [ ] 正式網域與四入口必要驗收，記錄guard complete與操作者時間。
- [ ] 使用者自行確認實際影響項目。移除舊部署／主機／備份另需明確批次授權與清單。

若沿用原RDS：新主機需同樣可達私有RDS網路與既有secret角色；不能把RDS公開或關掉TLS來解決連線。若改用新DB：先演練再切換，連線設定／角色／schema／媒體與journal必須配對。
