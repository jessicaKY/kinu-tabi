"""Fixed provider adapter over explicitly injected I/O; no credential discovery.

I/O contract: observe_mcp, probe_mcp, patch_mcp, get_mcp_operation,
observe_host, send_ssm, get_ssm. Tests supply all of them locally. Request bodies
are kept in memory; only sanitized acceptance facts are retained.
"""
from common import need, digest, sha
from evidence_store import receipt
import mcp_plan
import aws_gates
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'aws-preparation'))
import ssm_contract
import release_plan


class ProviderDriver:
    def __init__(self, contexts, io, evidence, source_commit, collector_hash):
        self.contexts, self.io, self.evidence = contexts, io, evidence
        self.source_commit, self.collector_hash = source_commit, collector_hash

    def context(self, op):
        context = self.contexts[op['id']]
        need(context['intentSha256'] == digest(op), '已審查操作與服務計畫不符')
        return context

    def prepare(self, op, now, batch_ticket):
        ctx = self.context(op)
        if op['service']=='worker-group':
            import worker_request
            acceptance=self.io.bootstrap_acceptance(op,ctx,now) if op['kind']=='resume' else None
            self._host_context=worker_request.context(op,ctx['bootstrapPlan'],batch_ticket,acceptance,now)
            return worker_request.request(self._host_context)
        if op['service'] == 'mcp':
            c = ctx['compiled']
            need(op['candidate'] == {'image': c['candidateImage'], 'revision': c['candidateRevision']} and
                 op['previous']['revision'] == c['previousRevision'] and
                 op['configurationSha256'] == c['protectedSha256'], 'MCP操作範圍不符')
            current = self.io.observe_mcp()
            if op['kind'] == 'stage':
                need(digest(current) == ctx['plan']['baselineSha256'], 'MCP正式基準已變')
                checked = mcp_plan.compile_candidate(ctx['plan'], current, now)
                summary={k:v for k,v in checked.items() if k not in ('stageRequest','stageRequestSha256')}
                need(checked == c or summary == c, 'MCP候選內容已變')
                return checked['stageRequest']
            probe = self.io.probe_mcp(c, now)
            return mcp_plan.promote_preview(c, current, probe, now)
        current = self.io.observe_host(op['service'])
        compiled = aws_gates.compile_guarded(ctx['plan'], ctx['baseline'], current['safety'], now)
        need(op['candidate'] == {'imageId': compiled['candidateImage']} and
             op['previous'] == {'imageId': compiled['expectedImage']} and
             op['configurationSha256'] == digest(compiled['configFiles']), 'AWS操作範圍不符')
        release_plan.assert_host_matches(compiled, current['selected'])
        need(current['executorSha256'] == ctx['executorSha256'] and sha(ctx['executorSha256']) and
             current['documentSha256'] == ctx['documentSha256'] and sha(ctx['documentSha256']) and
             current['sharedLockTicketVerified'] == batch_ticket and
             current['approvedBundleTicket'] == compiled['ticket'], '主機執行器／文件／共用鎖未核對')
        return ssm_contract.request_preview(compiled['ticket'], ctx['documentSha256'])

    def host_context(self,op,request,batch_ticket):
        import worker_request
        value=self._host_context
        need(value['operationId']==op['id'] and value['batchTicket']==batch_ticket and
             worker_request.request(value)==request,'Worker request context changed')
        return value

    def send(self, op, request):
        self.context(op)
        if op['service'] == 'mcp':
            result = self.io.patch_mcp(request)
            prefix = 'projects/' + mcp_plan.PROJECT + '/locations/asia-east1/operations/'
            need(result['name'].startswith(prefix) and len(result['name']) > len(prefix), 'Cloud Run操作ID不符')
            return result['name']
        result = self.io.send_ssm(request)
        import re
        value = result['Command']['CommandId']
        need(re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', value), 'SSM命令ID不符')
        return value

    def inspect(self, op, result_id):
        if op['service'] == 'mcp':
            result = self.io.get_mcp_operation(result_id)
            need(result['name'] == result_id, 'Cloud Run結果ID不符')
            if result.get('done') is not True: return 'pending'
            return 'failed' if 'error' in result else 'success'
        return ssm_contract.invocation_status(self.io.get_ssm(result_id), result_id)['status']

    def acceptance(self, op, result_id, ticket, now):
        ctx = self.context(op)
        if op['service']=='worker-group':
            import json,worker_request
            invocation=self.io.get_ssm(result_id)
            need(ssm_contract.invocation_status(invocation,result_id)['status']=='success','Worker host command not complete')
            raw=invocation.get('StandardOutputContent','')
            need(isinstance(raw,str) and len(raw)<=20000,'Worker output missing or too large')
            result=json.loads(raw)
            value=self.io.worker_context(ticket,op['id'])
            need(result['requestTicket']==digest(value) and result['ticket']==digest(ctx['bootstrapPlan']) and
                 result['kind']==op['kind'] and set(result['services'])==set(op['candidate']['images']),
                 'Worker host receipt identity mismatch')
            for role,image in op['candidate']['images'].items():
                r=result['services'][role]
                need(r['imageId']==image and r['uncertainWork']==0,'Worker result version or outcome mismatch')
                if op['kind']=='bootstrap':
                    need(r['pausedClaims'] is True and r['activeWork']==0 and r['configurationVerified'] is True,
                         'Candidate worker is not safely staged')
                else:need(r['pausedClaims'] is False and r['running'] is True,'Worker not resumed')
        elif op['service'] == 'mcp':
            current, c = self.io.observe_mcp(), ctx['compiled']
            if op['kind'] == 'promote':
                mcp_plan.verify_promoted(c, current)
            else:
                mcp_plan.verify_candidate(c, current)
                need(mcp_plan.traffic_rows(current['traffic']) == mcp_plan.traffic_rows(c['stagedTraffic']) and
                     mcp_plan.observed_traffic(current) == mcp_plan.traffic_rows(c['stagedTraffic']), '候選建立時流量意外改變')
        else:
            current = self.io.observe_host(op['service'])
            c = release_plan.compile_plan(ctx['plan'], ctx['baseline'], ctx['plan']['createdAt'])
            selected = current['selected']
            need(selected['imageId'] == c['candidateImage'] and selected['running'] is True and
                 selected['configFiles'] == c['configFiles'] and
                 selected['composeFiles'] == list(c['configFiles']) + [c['directory'] + '/release.json'] and
                 current['others'] == ctx['otherServices'] and current['schema'] == release_plan.SCHEMA,
                 'AWS映像、設定、其他服務或schema驗收失敗')
            if op['service'] == 'api': need(current['health'] == 'healthy', 'API健康檢查失敗')
            need(current['fenceHeld'] is True, '尚未驗收就恢復接新工作')
        return self.evidence.put(receipt('operation', digest(op), self.source_commit, now, self.collector_hash,
            {'ticket': ticket, 'resultId': result_id, 'identity': op['candidate'],
             'configurationSha256': op['configurationSha256'], 'passed': True}))
