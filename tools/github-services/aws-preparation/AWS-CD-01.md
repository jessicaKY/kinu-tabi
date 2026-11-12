# AWS-CD-01 權限候選，尚未授權或套用

設定帳戶478815938270，區域ap-east-2，唯一主機i-0822339ee16c1a738。完整機器可讀政策是同目錄 `AWS-CD-01.json`；固定文件是 `ssm-document.json`。這次只保存候選，不建立以下資源、不安裝主機程式。

|項次|日後請本人核准的具體變更|用途與界線|
|---|---|---|
|A1|新增OIDC provider `token.actions.githubusercontent.com`，audience只列`sts.amazonaws.com`|GitHub短期身分，無長效access key；若設定時已有provider須停下比對，不能覆蓋|
|A2|新增role `kinu-github-services-publisher`，inline policy `KinuFixedServiceRelease`|只允許指定immutable repo/owner/actor ID、main、aud/sub與工作流程名稱；最大session 1小時，請求15分鐘|
|A3|新增Command document `KinuPublishApprovedService` v1|2.2格式、Linux、唯一Ticket參數、64位小寫hex、ENV_VAR，執行固定root程式；沒有commands/URL/image/path參數。安裝與啟用仍未授權|
|A4|role取得SendCommand至A3與指定EC2；GetDocument/DescribeDocument只限A3|無AWS-RunShellScript文件權限、無SSM Session、無修改文件、無IAM／PassRole／RDS／密鑰／S3資料權限|
|A5|role取得ap-east-2的GetCommandInvocation，Resource為`*`|AWS此API不支援資源層級限制；持有其他command ID時也可能讀到該區其他命令輸出。程式會固定ID／主機，但這不是IAM隔離；核准時必須接受此限制，或另設受控結果管道再重審|

A1–A3由既有管理登入一次性設定，只列CreateOpenIDConnectProvider、CreateRole、PutRolePolicy、CreateDocument及讀回；**不把建立IAM或文件的權限交給publisher**。不需要AdministratorAccess、不建立使用者、不改既有EC2 AppRole。若名稱已存在、讀回不同或新權限需求出現，先停下列差異。未核准自動刪除或回復IAM資源。

2026-11-12官方AWS文件已列actor_id、repository_id、repository_owner_id、ref與workflow等GitHub條件鍵；本候選用immutable ID收緊原草稿。不能照搬舊的「只支援aud/sub」結論。實際AWS STS交換仍未測，設定前要重新唯讀盤點及測試政策，不能改寬條件來通過。

限制也明列：`workflow`是名稱，另一個main上的workflow可能使用相同名稱；它不等於GCP的workflow_ref完整路徑限制。`job_workflow_ref`只適用可重用workflow，本候選未假造此claim。`event_name`、`workflow_ref`與triggering_actor由未來controller檢查，未聲稱AWS IAM也保證。main管理者可改workflow，免費手動觸發不是不可繞過審批。

主機發布權、保存映像與資料復原是不同授權。上述候選不包含GHCR寫入、S3讀私有dump、映像轉出、docker load、主機安裝、正式部署或切流量。必須等共同鎖實際接線、主機完整guard、隔離測試與封存前版都完成，另行核准，才能啟用發布。

依據：[AWS OIDC條件鍵](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_iam-condition-keys.html)、[SSM服務授權表](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ssm.html)、[SSM參數與ENV_VAR](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-syntax-data-elements-parameters.html)。
