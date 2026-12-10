"""Durable, small CI/CD receipts in the same GitHub state branch.

Runner loss must not discard the proofs needed to inspect the existing batch.
Only typed summaries are accepted; raw provider settings and secrets are not.
"""
import base64
import hashlib
import json
from common import need, exact, sha
from evidence_store import EvidenceStore, canonical
from shared_store import PREFIX, BRANCH, blob_sha
import final_acceptance


class MissingEvidence(Exception): pass


class EvidenceWriteUnconfirmed(Exception):
    """A write may exist; never turn readback failure into another write."""
    pass


def checked_record(record):
    exact(record,'version kind subject sourceCommit checkedAt collectorSha256 facts')
    need(record['version']==1 and sha(record['subject']) and sha(record['sourceCommit'],40) and
         sha(record['collectorSha256']) and type(record['checkedAt']) is int and record['checkedAt']>=0,
         'Invalid durable evidence identity')
    kinds={'ci':'sourceCommit conclusion runId attempt','quota':'withinBudget paidOverageAllowed',
           'archives':'subject candidateSaved previousSaved restoreVerified sensitiveReviewPassed',
           'compatibility':'schema changesDatabase backwardCompatible order',
           'operation':'ticket resultId identity configurationSha256 passed'}
    if record['kind']=='final':
        if record['facts'].get('kind')=='cohost-final':
            import cohost_plan
            cohost_plan.validate_final(record['facts'])
        else:final_acceptance.validate(record['facts'])
    else:
        need(record['kind'] in kinds,'Unknown evidence kind')
        exact(record['facts'],kinds[record['kind']])
    if record['kind']=='operation':
        f=record['facts'];identity=f['identity']
        need(isinstance(identity,dict),'Invalid operation identity')
        def image_id(value):return isinstance(value,str) and value.startswith('sha256:') and sha(value[7:])
        if identity.get('mode')=='local-unix':
            import cohost_plan
            cohost_plan.validate_identity(identity)
        elif set(identity)=={'imageId'}:need(image_id(identity['imageId']),'Invalid image ID')
        elif set(identity)=={'images'}:
            from legacy_idle import ROLES
            need(isinstance(identity['images'],dict) and 1<=len(identity['images'])<=len(ROLES) and
                 set(identity['images'])<=set(ROLES) and
                 all(image_id(v) for v in identity['images'].values()),'Invalid worker identities')
        else:
            import mcp_plan
            exact(identity,'image revision')
            need(mcp_plan.image(identity['image']) and mcp_plan.revision(identity['revision']),'Invalid MCP identity')
        need(sha(f['ticket']) and sha(f['configurationSha256']) and type(f['passed']) is bool and
             isinstance(f['resultId'],str) and len(f['resultId'])<=256,'Invalid operation receipt')
    need(len(canonical(record))<=20000,'Evidence exceeds small receipt limit')


class RemoteEvidenceStore(EvidenceStore):
    def __init__(self,transport):
        self.transport=transport
        self.revisions={}


    @staticmethod
    def path(key):
        need(sha(key),'Invalid evidence hash')
        return 'release-state/service-evidence/'+key+'.json'

    def get(self,key):
        path=self.path(key)
        revision=self.revisions.get(key,'cd%2Fstate')
        response=self.transport('GET',PREFIX+'contents/'+path+'?ref='+revision,None)
        need(response.get('path')==path and response.get('type')=='file' and response.get('encoding')=='base64',
             'Invalid remote evidence response')
        raw=base64.b64decode(response['content'])
        need(len(raw)<=20000 and hashlib.sha256(raw).hexdigest()==key and blob_sha(raw)==response['sha'],
             'Remote evidence changed')
        record=json.loads(raw);checked_record(record)
        need(canonical(record)==raw,'Remote evidence is not canonical')
        return record

    def put(self,record):
        checked_record(record);raw=canonical(record);key=hashlib.sha256(raw).hexdigest()
        try:
            need(self.get(key)==record,'Stored evidence differs');return key
        except MissingEvidence:pass
        path=self.path(key)
        result=self.transport('PUT',PREFIX+'contents/'+path,{'branch':BRANCH,
            'message':'Preserve typed service acceptance receipt',
            'content':base64.b64encode(raw).decode()})
        # Read the exact commit acknowledged by this one PUT. A moving branch
        # can still serve its previous revision immediately after a write.
        try:
            need(result['content']['path']==path and result['content']['sha']==blob_sha(raw),
                 'Evidence write response unknown; read existing hash before any write')
            revision=result.get('commit',{}).get('sha')
            need(sha(revision,40),'Evidence commit response missing')
            self.revisions[key]=revision
            need(self.get(key)==record,'Evidence readback failed')
        except Exception as exc:
            raise EvidenceWriteUnconfirmed() from exc
        return key
