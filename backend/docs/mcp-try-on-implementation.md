# MCP 試穿實作與實測

## 2026-10-23 最新狀態（優先於下方歷史紀錄）

Cloud Run asia-east1 transport 與 AWS ap-east-2 業務路由已發布。共 14 個工具，新增門市、方案、庫存、名額及本人草稿。隔離 MCP／PostgreSQL／FastAPI 回歸通過 58 項、0 次 Google；包含關閉 AI 冷啟動及商品查詢。Codex 原生 app-server 已從私人 header helper 取得會員授權並辨識 14 個工具，證據見 codex-mcp-discovery-2026-10-23.json；雲端查詢實測另記 cloud-mcp-query-acceptance-2026-10-23.json。

使用者本輪明確要求先完成查詢、暫不開雲端生成。TRY_ON_ENABLED=false，未建立 Google 聯合身分權限、未開雲端試穿 worker、未執行最後一張 M1。既有生成工具的存在不代表目前雲端生成可用。MCP 不可付款／保留／取消／退款或使用管理員權限。

下列八工具、本機 DB0014、未部署 Cloud Run 等描述，均為 10/22 的歷史驗收範圍，不是當前狀態。當前 DB 為 0017，端點、執行限制與版本見 deploy/cloud-run/deployment-plan.json。

## 2026-10-22 歷史紀錄

2026-10-22：**本機 MCP client → 獨立 MCP Server → FastAPI → PostgreSQL佇列 → worker → Google Try-On → MCP ImageContent已完成實測。** 本輪尚未部署Cloud Run／公開HTTPS，也未替任何外部雲端agent安裝連線。

## 真實生成證據

使用官方SDK 2.3 Streamable HTTP，依序initialize、list_tools與call_tool。由使用者明確批准建立90天本人token，僅存本機私有檔；DB只存雜湊、擁有者及時間。

- 人物：material-previews/shop-model-bases-v1/male-neutral-v1.png。
- 和服：material-previews/M1.jpg，原核准參考截圖；商品ID kimono-male-202610-m1，不是預製穿搭圖。
- Job：30c60d4f4efde7be5e4affb1a478252b，source=MCP、SUCCEEDED；一次create_try_on、Google sampleCount=1，沒有自動重送。
- get_try_on_result(include_image=true)取得ImageContent，存為data/try-on-private/experiments/2026-10-22/google-vto-M1-mcp-001.png，已直接貼給使用者。
- 1122×1402、1,527,120bytes；SHA與前後額度見mcp-real-acceptance-2026-10-22.json。
- MCP目前日本日2026-10-23用1剩2；網站同日用0剩5，未扣網站額度。因已跨過日本午夜，不能拿上一日網站剩4次當成當前數值。
- 到期UTC2026-10-23 15:00，即台北10/23 23:00、日本10/24 00:00。MCP媒體不入網站生成圖列表或收藏；網站圖仍保存7天。
- 店家合成模特兒依使用者要求留存的實驗匯出與一般會員媒體分開；一般會員照片不建立實驗副本。

## 功能與範圍

八個工具：connection_status、list_kimonos、prepare_member_photo_upload、validate_member_photo、list_member_photos、create_try_on、get_try_on_result、delete_member_photo。

處理照片前須明確同意，每次生成另確認。專用工具回一次raw PUT URL，client直接傳選定檔案，再驗證／去EXIF；不把原圖base64塞進模型工具參數，MCP不回傳本人原圖或其讀取URL。生成使用本人照片ID；結果可回短效URL或ImageContent。

每日3次與網站5次分開、日本午夜換日；同時一個MCP任務、同鍵不重扣、未知結果不自動重送。結果完成當天日本午夜到期，讀取即刻查核、worker刪實體檔。90天token可隨時撤銷或重建；每次HTTP請求由FastAPI重驗雜湊／期限／刪帳識別，不能用MCP token操作網站帳號、付款或管理員。

本輪沒有付款／退款／預約取消／管理員工具，亦未加入場景、獨立換帶、MCP預約草稿或庫存／名額工具。list_kimonos只查六款素材，不代表保留庫存。

## 部署與會員連線

本機DB0014_mcp_try_on：既有session/job新增來源（舊資料預設WEBSITE），新增mcp_tokens/mcp_daily_usage；升版前備份data/retention/backups/pre-mcp-20261022-2313.dump。沒有套其他對話開發中的0015付款migration。

```sh
docker compose -f compose.yaml -f compose.try-on.yaml up -d --build api try-on-worker lifecycle-worker mcp-server
```

.env的MCP_ENABLED=true、MCP_PUBLIC_ENDPOINT=http://127.0.0.1:8001/mcp。MCP容器只有FastAPI位址，無Google憑證或DB密碼。Streamable HTTP、stateless、Host／Origin防護、64KB請求上限、每次驗token。

會員頁/account/mcp已實測：token有效，設定JSON下載成功，範本只有URL與token佔位字；將本人token私下填入支援HTTP MCP的本機agent設定，不貼入對話或版控。各agent設定格式依其客戶端為準，本站不自動修改其他程式設定。127.0.0.1僅限同台電腦；外部雲端agent需要公開可達的HTTPS MCP與後端，本輪沒有完成該部署。

## 測試與重跑

- 36項標準MCP HTTP＋真實PostgreSQL隔離檢查：token、越權、原圖不回傳、同意、冪等、每日3次、網站額度隔離、午夜立即拒讀與實體清理、不入收藏；3次假provider、0次Google。
- 原網站128項回歸通過；React67項與正式建置通過。
- mcp-isolated-acceptance-2026-10-22.json為模擬驗收；mcp-real-acceptance-2026-10-22.json為本次唯一真實Google驗收，兩者分開。
- app/mcp_smoke.py預設dry run，--execute才生成；先寫私有receipt、只create一次，失敗先查原job，不換key重送。額外生圖需另外取得素材及次數授權。

官方SDK依據：[ASGI](https://py.sdk.modelcontextprotocol.io/run/asgi/)、[Context](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/handlers/context.md)。
