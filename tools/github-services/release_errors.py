"""Public failure reports contain only fixed labels, never exception payloads."""
from common import Stop
from github_transport import GithubFailure
from remote_evidence import MissingEvidence,EvidenceWriteUnconfirmed


class ConfirmationRequired(Stop): pass


STAGES={
    ('identity_check','context'):'identity-and-quota',
    ('aws_identity_check','context'):'identity-and-quota',
    ('service_identity','context'):'identity-and-quota',
    ('github_ci','collect'):'ci',
    ('preflight_collectors','collect_ci'):'ci',
    ('preflight_collectors','file_json'):'archive-read',
    ('preflight_collectors','collect_quota'):'quota-and-capacity',
    ('preflight_collectors','seal'):'evidence-save',
    ('remote_evidence','put'):'evidence-save',
    ('remote_evidence','get'):'evidence-read',
    ('shared_store','read_at'):'state-read',
    ('shared_store','write'):'state-write',
    ('shared_store','archive'):'final-archive',
    ('service_controller','prepare'):'prepare',
    ('service_controller','preflight'):'preflight',
    ('service_controller','dispatch'):'dispatch',
    ('service_controller','inspect'):'inspect',
    ('service_controller','complete'):'complete',
    ('update_runner','archives'):'archive-read',
    ('update_runner','installation'):'installation',
    ('live_acceptance','collect'):'final-acceptance',
}


def report(exc):
    stage='release'
    tb=exc.__traceback__
    while tb is not None:
        frame=tb.tb_frame
        stage=STAGES.get((frame.f_globals.get('__name__'),frame.f_code.co_name),stage)
        tb=tb.tb_next
    result={'completed':False,'code':'RELEASE_CHECK_FAILED','stage':stage,
            'message':'本批未完成；先查核既有批次，不重送、不強制解鎖。'}
    if isinstance(exc,ConfirmationRequired):
        result.update(code='CONFIRM_REQUIRED',stage='input',
                      message='尚未勾選本人確認；本次在讀取批次或送出部署前停止。')
    elif isinstance(exc,EvidenceWriteUnconfirmed):
        result.update(code='EVIDENCE_WRITE_UNCONFIRMED',stage='evidence-readback',
                      message='證據已收到寫入回應，但固定版本讀回未確認；保留同批次，只查核、不重寫。')
    elif isinstance(exc,MissingEvidence):
        result.update(code='EVIDENCE_NOT_FOUND',message='必要證據尚未讀到；保留同批次並查核原寫入。')
    # Follow only our known wrapper. Arbitrary cause chains are never exposed.
    cause=exc.__cause__ if isinstance(exc,EvidenceWriteUnconfirmed) else exc
    if isinstance(cause,GithubFailure):
        if cause is exc:result['code']='GITHUB_HTTP_FAILED' if cause.status else 'GITHUB_TRANSPORT_FAILED'
        result.update(method=cause.method,resource=cause.resource)
        if cause.status:result['httpStatus']=cause.status
    elif not isinstance(exc,(Stop,MissingEvidence,EvidenceWriteUnconfirmed)):
        result['code']='UNEXPECTED_RELEASE_ERROR'
    return result
