# KINU TABI 小幫手

1. 解壓縮，在 Codex 將專案資料夾設為這個 `kinu-tabi-codex` 資料夾。
2. 開啟根目錄 `mcp.json`，把 `REPLACE_WITH_YOUR_PRIVATE_TOKEN` 換成會員中心取得的本人 token，保留前面的 `Bearer `，存檔。
3. 首次依 Codex 提示信任此專案／確認啟用 Plugin 後，開新對話，輸入 `@` 選取 **KINU TABI**，再說「我想預約下週六京都的情侶和服」。
4. 小幫手詢問資料並經你確認後建立草稿；最後回網站確認資料、取得報價並自行付款。草稿不保留名額或庫存。

只改這一行中的佔位文字：

```json
"Authorization": "Bearer REPLACE_WITH_YOUR_PRIVATE_TOKEN"
```

不需要找 `headerScheme`，也不需要執行 token 安裝腳本。套件含專案專用 Plugin 市集與啟用設定；首次仍須在 Plugins 目錄的 **KINU TABI 本機套件** 來源安裝／啟用一次 **KINU TABI**，單純開檔不等於已安裝。Codex 僅在信任專案後載入專案設定。若目前對話未更新，請完全退出並重開 Codex，再開新對話。

Token 只放此裝置的 `mcp.json`，不要貼入對話、截圖或分享已設定的資料夾；`.gitignore` 已排除此檔。要分享請重新下載乾淨 ZIP。重建 token 後在這裡換新值，再重開對話。

只有檔案設定正確不代表連線已成功：首次先請小幫手查詢連線狀態；失效時回會員頁重建，不要把 token 告訴助理。照片處理同意、每次AI生成確認及付款均各自獨立。
