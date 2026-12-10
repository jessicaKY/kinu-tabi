"""Fixed SSM transport with fresh shared intent, no arbitrary shell or retries."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
import re
import subprocess
import sys
import time

from common import need, digest, sha
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'aws-preparation'))
import ssm_contract
from release_plan import REGION

COMMAND_ID=r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'
DOC_SHA=ssm_contract.RUNTIME_DOCUMENT_SHA


@contextmanager
def memory_json_handle(body):
    need(hasattr(os,'memfd_create'),'Linux anonymous memory handle required')
    raw=json.dumps(body).encode();need(len(raw)<=64000,'SSM input too large')
    fd=os.memfd_create('kinu-ssm-input',os.MFD_CLOEXEC)
    try:
        os.fchmod(fd,0o600);need(os.write(fd,raw)==len(raw),'Incomplete SSM input')
        os.lseek(fd,0,os.SEEK_SET);yield fd
    finally:os.close(fd)


class AwsServiceIO:
    def __init__(self,credentials,store,*,run=subprocess.run,clock=time.time,json_handle=memory_json_handle):
        self.credentials,self.store,self.run,self.clock,self.json_handle=credentials,store,run,clock,json_handle

    def call(self,operation,body):
        need(operation in ('send-command','get-command-invocation'),'Unapproved SSM operation')
        if operation=='send-command':
            tickets=body.get('Parameters',{}).get('Ticket',[])
            need(isinstance(tickets,list) and len(tickets)==1 and sha(tickets[0]) and
                 body==ssm_contract.runtime_request_preview(tickets[0],DOC_SHA),'SSM body outside fixed scope')
        else:
            need(set(body)=={'CommandId','InstanceId','PluginName'} and
                 re.fullmatch(COMMAND_ID,body.get('CommandId','')) and
                 body['InstanceId']==ssm_contract.INSTANCE and body['PluginName']=='publishApproved',
                 'SSM readback outside fixed scope')
        credentials=self.credentials()
        need(set(credentials)=={'AccessKeyId','SecretAccessKey','SessionToken','Expiration'},'Explicit temporary credentials required')
        env={'PATH':'/usr/local/bin:/usr/bin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8',
             'AWS_CONFIG_FILE':'/dev/null','AWS_SHARED_CREDENTIALS_FILE':'/dev/null',
             'AWS_EC2_METADATA_DISABLED':'true','AWS_MAX_ATTEMPTS':'1','AWS_RETRY_MODE':'standard',
             'AWS_PAGER':'','AWS_CLI_AUTO_PROMPT':'off','AWS_DEFAULT_REGION':REGION,
             'AWS_ACCESS_KEY_ID':credentials['AccessKeyId'],'AWS_SECRET_ACCESS_KEY':credentials['SecretAccessKey'],
             'AWS_SESSION_TOKEN':credentials['SessionToken']}
        with self.json_handle(body) as fd:
            result=self.run(['aws','ssm',operation,'--region',REGION,'--output','json','--no-cli-pager',
                '--cli-connect-timeout','10','--cli-read-timeout','20','--cli-input-json','file:///proc/self/fd/'+str(fd)],
                pass_fds=(fd,),capture_output=True,text=True,timeout=45,env=env)
        if operation=='get-command-invocation' and result.returncode!=0 and re.search(
                r'An error occurred \(InvocationDoesNotExist\) when calling the GetCommandInvocation operation:',
                result.stderr or ''):
            # SSM may acknowledge SendCommand before its invocation is readable.
            # This is a pending read of a known ID, never permission to resend.
            return dict(body,DocumentName=ssm_contract.DOCUMENT,Status='Pending',ResponseCode=-1,
                        invocationNotYetVisible=True)
        need(result.returncode==0 and len(result.stdout)<=128000,'SSM response unavailable; retain intent and inspect before any write')
        return json.loads(result.stdout)

    def send_ssm(self,request):
        ticket=request.get('Parameters',{}).get('Ticket',[None])[0]
        need(sha(ticket) and request==ssm_contract.runtime_request_preview(ticket,DOC_SHA),'SSM request outside approved fixed document')
        state,_=self.store.read();active=state.get('active') or {}
        now=int(self.clock())
        if active.get('operation',{}).get('service')=='database-cohost':
            import cohost_request
            cohost_request.verify(state,active.get('hostContext',{}),ticket,now)
            need(active.get('phase')=='services-requested' and 0<=now-active['requestedAt']<=60,
                 'Cohost dispatch already sent or stale')
        elif active.get('operation',{}).get('service')=='worker-group':
            import worker_request
            worker_request.verify(state,active.get('hostContext',{}),ticket,now)
            need(active.get('phase')=='services-requested' and 0<=now-active['requestedAt']<=60,
                 'Grouped worker dispatch already sent or stale')
        elif active.get('operation',{}).get('service')=='api':
            import api_request
            api_request.verify(state,active.get('hostContext',{}),ticket,now)
            need(active.get('phase')=='services-requested' and 0<=now-active['requestedAt']<=60,
                 'API dispatch already sent or stale')
        else:
            self.verify_single_intent(state,active,request,now)
        result=self.call('send-command',request)
        cmd=result.get('Command',{})
        need(re.fullmatch(COMMAND_ID,cmd.get('CommandId','')) and
             cmd.get('InstanceIds')==[ssm_contract.INSTANCE] and
             cmd.get('DocumentName') in (ssm_contract.DOCUMENT,ssm_contract.DOCUMENT_ARN) and
             cmd.get('DocumentVersion')==request['DocumentVersion'] and cmd.get('Parameters')=={'Ticket':[ticket]},
             'SSM result identity changed; never resend')
        return result

    @staticmethod
    def verify_single_intent(state,active,request,now):
        need(state.get('authority')=='github' and state.get('enabled') is True and
             state.get('macPublisherEnabled') is False and not state['published'].get('recoveryRequired'),
             'Shared authority unavailable')
        need(active.get('phase')=='services-requested' and sha(active.get('ticket')) and
             digest(active['plan'])==active['ticket'] and active['plan']['expiresAt']>now and
             active['publishedBefore']==state['published'] and 0<=now-active['requestedAt']<=60 and
             active['plan']['operations'][active['index']]==active['operation'] and
             active['operation']['service'] in
                 ('api','hold-expiry','payment-reconcile','lifecycle-worker','try-on-worker') and
             active['requestSha256']==digest(request),'SSM write lacks fresh durable intent')

    def get_ssm(self,command_id):
        need(isinstance(command_id,str) and re.fullmatch(COMMAND_ID,command_id),'Invalid SSM command ID')
        result=self.call('get-command-invocation',{'CommandId':command_id,'InstanceId':ssm_contract.INSTANCE,
            'PluginName':'publishApproved'})
        # AWS returns the exact document ARN when SendCommand used that ARN.
        # Normalize only our pinned account/region/document, never an arbitrary ARN.
        if result.get('DocumentName')==ssm_contract.DOCUMENT_ARN:
            result=dict(result,DocumentName=ssm_contract.DOCUMENT)
        ssm_contract.invocation_status(result,command_id)
        return result
