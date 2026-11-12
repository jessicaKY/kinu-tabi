"""Fixed request preview only. No AWS client, credentials, network or send method."""
from release_plan import ACCOUNT, REGION, INSTANCE, full_sha, need

DOCUMENT='KinuPublishApprovedService'
DOCUMENT_ARN=f'arn:aws:ssm:{REGION}:{ACCOUNT}:document/{DOCUMENT}'
INSTANCE_ARN=f'arn:aws:ec2:{REGION}:{ACCOUNT}:instance/{INSTANCE}'

def request_preview(ticket,document_hash):
    need(full_sha(ticket) and full_sha(document_hash),'核對碼或固定文件hash不符')
    return {'DocumentName':DOCUMENT_ARN,'DocumentVersion':'1','DocumentHash':document_hash,
        'DocumentHashType':'Sha256','InstanceIds':[INSTANCE],'Parameters':{'Ticket':[ticket]},
        'TimeoutSeconds':120,'MaxConcurrency':'1','MaxErrors':'0',
        'Comment':'KINU fixed service ticket '+ticket,
        'CloudWatchOutputConfig':{'CloudWatchOutputEnabled':False}}

def invocation_status(value,command_id):
    need(value['CommandId']==command_id and value['InstanceId']==INSTANCE and
         value['DocumentName']==DOCUMENT and value['PluginName']=='publishApproved',
         '命令、主機或固定文件不符')
    status=value['Status']
    if status in ('Pending','InProgress','Delayed','Cancelling'):return {'status':'pending'}
    if status=='Success' and value['ResponseCode']==0:
        return {'status':'success','hostEvidenceStillRequired':True}
    return {'status':'failed','recoveryRequired':True}

DOCUMENT_BODY={
    'schemaVersion':'2.2','description':'Fixed approved KINU service ticket; preparation candidate only',
    'parameters':{'Ticket':{'type':'String','interpolationType':'ENV_VAR','allowedPattern':'^[0-9a-f]{64}$'}},
    'mainSteps':[{'action':'aws:runShellScript','name':'publishApproved',
        'precondition':{'StringEquals':['platformType','Linux']},
        'inputs':{'timeoutSeconds':'120','runCommand':[
            'set -eu',
            'test -n "${SSM_Ticket:-}"',
            'exec /usr/bin/python3 -I /opt/kinu/cd/host_executor.py --ticket "$SSM_Ticket"']}}]}


# Runtime v2 changes only the execution time bound, never the fixed command.
RUNTIME_DOCUMENT_SHA='61da3f11dea9fb7da82d16c52f0bc314fee3fa05c71d3e0abcd2ff8c130ec833'
# AWS DescribeDocument v2 hashes the exact submitted UTF-8 text, whereas our
# review digest above hashes canonical JSON with its trailing newline.
RUNTIME_AWS_DOCUMENT_SHA='2143e4cdb8d24038545e48eef07aedb3a8e45308ff8d2dcd6e2b33a002969f76'

def runtime_request_preview(ticket,document_hash):
    need(document_hash==RUNTIME_DOCUMENT_SHA,'Runtime document digest not approved')
    value=request_preview(ticket,document_hash)
    value['DocumentVersion']='2'
    value['DocumentHash']=RUNTIME_AWS_DOCUMENT_SHA
    return value
