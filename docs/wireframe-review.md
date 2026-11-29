# Wireframe 更新與驗證紀錄

更新日期：2026-11-28（台灣時間）。

**已依目前網站與程式更新 HTML Wireframe，共 58 個畫面／狀態。** README 連至這份更新後的文件。

## 文件與實作依據

- [目前 HTML Wireframe](wireframes/index.html)：可逐頁切換，包含桌機與手機預覽。
- [畫面定義](wireframes/screens.json) 與 [產生程式](wireframes/update_wireframes.py)：更新後執行 `python3 docs/wireframes/update_wireframes.py` 即可重建 HTML。
- 本機實作來源：`jessicaKY/kinu-tabi`，HEAD `c4f59d2cfad34748a2c9db43b99032ba9ad859a7`。未宣稱部署與此 commit 完全相同。
- 瀏覽器核對正式網站首頁、預約、Try-on、MCP、方案、外拍比較、使用流程及門市頁；會員與後台依目前 React 程式核對。
- 舊版保存在 [2026-10-16 歷史副本](wireframes/history/index-20261016.html)，供追溯使用。

## 已完成的更新

| 編號 | 項目 | 更新後內容 |
|---|---|---|
| WF1 | 預約流程 | 改為門市與人數、日期時段、逐人搭配、攝影加值、聯絡資料、摘要確認共六步；付款另列後續狀態，不算第七步。 |
| WF2 | Try-on | 統一尺寸；女生可選腰帶、男生無可選配件。補上情侶兩人獨立照片、原圖刪除、生成確認與結果畫面。 |
| WF3 | MCP | 區分公開查詢／選款與會員 token 功能；新增需求、逐人選款、原對話收到搭配三個畫面，分別標示助手操作、本人確認與系統回傳。 |
| WF4 | 方案與首頁 | 方案使用城市、同行對象、搜尋及排序；首頁更新為主視覺、推薦表單、體驗說明、AI 預覽、風格靈感、FAQ 與結尾行動區。 |
| WF5 | 攝影 | 外拍比較路徑改為 `/photography`；預約只提供符合方案的室外攝影加值，棚拍列為現場洽詢。 |
| WF6 | 日期、聯絡與報價 | 日期依未來 12 個月說明；聯絡欄位為姓名、Email、含國碼電話；區分取得報價、保留與付款。 |
| WF7 | 會員與帳號 | 校正登入、註冊、驗證、重設密碼、生成圖、預約列表與詳情路徑；移除目前沒有的篩選及註冊欄位。 |
| WF8 | 到店票券 | 預約當天日本時間 00:00–23:59 可報到；動態 QR 每 5 分鐘更新，使用一次即失效。 |
| WF9 | 門市與後台 | 門市改為實際兩間門市；後台依現行預約、交易、報到、庫存、出借、名額、商品、退款管理內容整理。 |
| WF10 | 文件操作 | 更新導覽、按鈕去向、男女選項切換與情侶狀態切換；保留低擬真圖片版位。 |

主要來源為 `react/src/pages/` 下的 `Home.tsx`、`Plans.tsx`、`Booking.tsx`、`TryOn.tsx`、`Auth.tsx`、`Account.tsx`、`Admin.tsx`、`Guide.tsx`、`Information.tsx`、`StoreDirectory.tsx`，以及後台元件、`mcp-preview/selection_bridge.py` 和 `backend/app/catalog_mcp.py`。各畫面也附個別來源。

## 本次實際驗證

以本機 loopback 靜態預覽，在 Chrome 檢查更新後 HTML：

- 桌機與 390 px 手機寬度各切換全部 58 個畫面：標題正常顯示，沒有頁面橫向溢出。
- 實際點選六步預約的「下一步」及「上一步」，確認順序與目標畫面。
- 檢視渲染畫面及節點位置：桌機步驟 1–6 由左向右；手機由上向下，起點與終點順序正確。
- 切換男生和服後，款式更新且腰帶選單隱藏；選取情侶方案後，顯示兩位各自的照片與生成控制。
- 實際點選 MCP 需求 → 選款 → 回傳三個文件畫面的操作按鈕。
- 驗證完成後已恢復瀏覽器原本視窗尺寸。

驗證資料：[逐頁渲染紀錄](wireframes/previews/render-checks.json)、[桌機預約畫面](wireframes/previews/booking-desktop.jpg)、[手機預約畫面](wireframes/previews/booking-mobile.jpg)、[MCP 選款畫面](wireframes/previews/mcp-picker-desktop.jpg)。

這是目前實作的介面結構文件。線框按鈕只切換文件狀態，不連接 API，也不保留完整表單資料；本次驗證不包含真實照片上傳、生成、付款或後台資料異動。
