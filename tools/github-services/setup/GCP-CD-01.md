# GCP-CD-01：MCP發布身分設定

2026-11-12 本人明確核准後已套用十步，逐項讀回通過，2個自訂角色／5個綁定／0個使用者金鑰；原revision與100%流量未變。證據output/cd-services-20261112/gcp-identity-verified.json，已保存同一cd/state並解除設定鎖。GitHub真實身分交換尚未執行，第四步未完成。設定程式gcp_identity_setup.py預設只印方案；不要重跑已套用的整批設定。完整命令在output/cd-services-20261112/gcp-identity-plan.json；方案SHA256為04842dcfb74292963cc099e505c78156f18d5630465b7165458269ff6f7553d8。

## 明確範圍

Google Cloud專案project-b089868a-2341-4678-b6d（231806797310），asia-east1既有服務kinu-tabi-mcp-test。

1. 新服務帳戶kinu-github-publisher，不建立金鑰。
2. 新WIF pool kinu-github-cd、provider github。僅接受GitHub owner ID55948621、repository ID1410039264、main、services-cd.yml、workflow_dispatch、actor ID55948621同時相符的短期身分。不更改既有kinu-aws-test預測身分。
3. 自訂kinuMcpServiceUpdater只有run.services.get/update，僅綁既有kinu-tabi-mcp-test。
4. 自訂kinuMcpOperationReader只有run.operations.get，專案層讀取執行結果；無專案修改權。
5. 既有runtime帳戶kinu-mcp-runtime只授予serviceAccountUser；既有kinu-mcp-test registry只授予reader，不含上傳。
6. 新publisher只接受上述pool指定repository的workloadIdentityUser，不授予使用者或其他repo。

## 權限的實際影響

run.services.update可修改該服務版本、設定與流量，IAM無法限制為「只改image一欄」。已部署程式會以既有runtime身分執行，能使用該身分既有資源。共用鎖與已審閱workflow約束正常操作，不能聲稱管理者或被修改的workflow無法繞過。因此這是新增敏感系統存取權，須本人明確確認後才套用。

本設定批次只建立身分與綁定，不建立revision、不改正式流量、不開新Cloud Run/VM/registry、不上傳映像、不開啟API、不改付款或預算，不授予owner/editor/admin、服務建立/刪除、讀取secret值或IAM改權權限。原有較廣的管理員帳戶不在本批撤權範圍。

## 費用與後續

IAM API本身免費；本批不新增計算或儲存資源。實際Actions、建置、registry上傳/下載及Cloud Run執行仍須另外查額度；未知即停。不得把身分建立成功說成第四步部署驗收成功。

套用前只讀確認project number、所需API、名稱未占用及現有revision/runtime；任一不同停下審查，不覆蓋。套用需指定已審閱的plan hash，各步寫journal；失敗先讀雲端和journal，不整包重送。完成後逐項讀回bindings/condition，先做不部署的GitHub身分驗證，再接服務流程測試。首次實際服務版本及流量變更仍須具體候選與本人操作確認。

復原身分設定可停用此provider以阻止新token；已簽發短期token在到期前仍可能有效。撤銷本批服務/執行身分/registry綁定須逐項核對，不能刪除既有kinu-aws-test或runtime帳戶。這份說明不自動授權刪除。

官方依據（2026-11-12）：https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines 、 https://docs.cloud.google.com/run/docs/reference/iam/roles 、 https://cloud.google.com/products/iam 。
