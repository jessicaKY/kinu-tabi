# KINU TABI 小幫手

當使用者安排KINU TABI和服體驗時，先讀skills/kinu-tabi-booking/SKILL.md，使用本套件的六步、日期及庫存規則。第3步由公開MCP start_outfit_selection及wait_for_outfit_selection完成看圖選款和同串接續；公開連線名稱kinu-tabi-catalog，網址見mcp.json。不要把會員token貼進對話。會員功能僅在本人已配置有效憑證時使用；未配置時透過本機skills/kinu-tabi-booking/scripts/booking_link.py產生完整資料帶入連結。這些規則只適用KINU TABI預約，不影響其他工作。

在KINU TABI情境要求本人試穿、看穿上和服的效果、比較兩套或詢問場景時，先讀skills/kinu-tabi-tryon/SKILL.md。只能使用實際已載入的會員MCP官網Google試穿工具；工具未提供或驗證失敗時停止試穿，不轉用ImageGen或其他生圖工具。使用者只要求檢查連線與工具時，不上傳照片、不生成、不重建token。
