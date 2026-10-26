# KINU TABI｜現行服務來源與伺服器建置

新電腦／伺服器請先讀 [建置與移轉流程](server/README.md)。首次 clone 指定 `server/current`；既有 `main` 保留早期原型，不能拿來建立現行服務。

[現行版本](server/release.json) · [每次更新規則](server/MAINTENANCE.md) · [完整資料移轉清單](server/MIGRATION.md)

# KINU TABI｜AI 和服風格預覽＋門市預約

KINU TABI 是面向首次赴日旅客的虛構和服租借服務。本專案以「三分鐘內找到適合方案並開始預約」為核心，透過 AI 和服風格預覽降低款式選擇焦慮，並把收藏的造型直接帶入門市預約流程。

## 資料夾結構

- `kinu-tabi-Spec/`：網站架構、需求書、軟體規格與報告計畫。
- `web/`：網站原型與圖片素材。
- `output/`：簡報、講稿與 Word 文件。
- `scripts/`：文件產製腳本。

## 文件索引

1. [網站架構](./kinu-tabi-Spec/01-website-architecture.md)
2. [產品需求書 PRD](./kinu-tabi-Spec/02-product-requirements.md)
3. [軟體需求規格書 SRS](./kinu-tabi-Spec/03-software-requirements.md)
4. [三階段報告與開發計畫](./kinu-tabi-Spec/04-three-stage-report-plan.md)

前三份文件是需求與實作的完整母版；第四份文件把內容收斂為適合與老師討論、並可在 10/12、10/26、11/16 分階段報告的版本。若時間不足，以第四份文件定義的核心 MVP 為最高優先。

## 建議作品集呈現順序

1. 問題背景與競品觀察
2. 目標使用者與核心痛點
3. 資訊架構與關鍵流程
4. AI 風格預覽設計
5. 預約與即時計價設計
6. 錯誤、空狀態與隱私設計
7. 桌機／手機高保真畫面
8. Prototype 限制、驗證結果與下一步

> 本作品中的 AI 圖像應標示為 Prototype 或示意。AI 圖像僅供款式與配色參考，實際顏色、紋樣位置及穿著效果以門市實品為準。
