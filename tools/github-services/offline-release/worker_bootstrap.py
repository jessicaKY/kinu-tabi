"""One-time worker fence installation, distinct from image-only releases.

The runtime adapter must pin exact containers and independently read GitHub before
each mutation. This protocol never treats an idle DB count as a process fence.
No default cloud/host adapter or executable entrypoint is supplied here.
"""
from common import need, exact, digest, sha, fresh
from legacy_idle import ROLES,source_boundary,verify_frozen

ROOT='/opt/kinu/cd'


def compile_plan(plan,now):
    exact(plan,'version kind sourceCommit createdAt expiresAt baselineSha256 services archive '
               'ciEvidence approval schema changesDatabase')
    need(plan['version']==1 and plan['kind']=='install-worker-fences' and sha(plan['sourceCommit'],40),
         'Wrong bootstrap plan')
    fresh(plan['createdAt'],now,3600)
    need(type(plan['expiresAt']) is int and now<plan['expiresAt']<=plan['createdAt']+3600 and
         sha(plan['baselineSha256']) and sha(plan['ciEvidence']),'Expired or unverified bootstrap')
    need(plan['schema']=='0019_image_edits' and plan['changesDatabase'] is False,'Database changes forbidden')
    need(plan['approval']=={'actor':'jessicaKY','installFences':True,'replaceWorkers':True,
                          'briefWorkerPause':True,'automaticRollback':False,'restoreUnchangedOriginalsOnPrecheckFailure':True},'Missing explicit bootstrap approval')
    exact(plan['archive'],'sha256 bytes sourceCommit reviewEvidence restoreEvidence')
    a=plan['archive']
    need(sha(a['sha256']) and type(a['bytes']) is int and 0<a['bytes']<=512000000 and
         sha(a['sourceCommit'],40) and sha(a['reviewEvidence']) and sha(a['restoreEvidence']),
         'Unverified worker archive')
    need(set(plan['services'])==set(ROLES),'Bootstrap requires exactly the four reviewed workers')
    compiled={}
    ticket=digest(plan)
    for role,item in plan['services'].items():
        exact(item,'containerId previousImage candidateImage sourceSha256 candidateSourceSha256 '
                   'fenceSha256 composeFiles composeOrder configurationSha256')
        need(sha(item['containerId']) and all(isinstance(item[k],str) and item[k].startswith('sha256:') and
             sha(item[k][7:]) for k in ('previousImage','candidateImage')) and
             item['previousImage']!=item['candidateImage'],'Worker identity missing')
        need(all(sha(item[k]) for k in ('sourceSha256','candidateSourceSha256','fenceSha256','configurationSha256')),
             'Missing source/configuration guard')
        files=item['composeFiles']
        order=item['composeOrder']
        need(isinstance(order,list) and len(order)==len(set(order)) and set(order)==set(files),
             'Compose order must bind the entire original chain')
        need(isinstance(files,dict) and 1<=len(files)<=20,'Invalid compose chain')
        import re
        need(all(re.fullmatch(r'/opt/kinu/[A-Za-z0-9_./-]+',p) and '..' not in p.split('/') and sha(h)
                 for p,h in files.items()),'Compose path outside fixed host root')
        directory=ROOT+'/worker-fences/'+role
        compiled[role]={'containerId':item['containerId'],'imageId':item['candidateImage'],
            'fenceDirectory':directory,'override':{'services':{role:{'image':item['candidateImage'],
                'environment':{'KINU_CD_FENCE_DIR':'/run/kinu-cd','KINU_CD_IMAGE_ID':item['candidateImage']},
                'volumes':[{'type':'bind','source':directory,'target':'/run/kinu-cd','read_only':False,
                            'bind':{'create_host_path':False}}]}}}}
    return {'ticket':ticket,'services':compiled,'changesConfiguration':True,
            'databaseWrites':False,'preservePreviousImages':True,'automaticResume':False}


def stage(plan,io,journal,now):
    """Stage paused replacements; failures always retain the shared lock.

No replacement is attempted until every original worker is continuously frozen
at the exact final sleep, and a second DB read confirms no uncertain outcomes.
If a pre-replacement probe fails, only the explicitly approved restoration of
unchanged original processes is allowed. Once termination starts, failures retain
the paused state for reviewed recovery; no image rollback happens implicitly.
"""
    compiled=compile_plan(plan,now);ticket=compiled['ticket']
    io.authority(ticket,'worker-bootstrap-requested')
    baseline=io.observe_all()
    need(digest(baseline)==plan['baselineSha256'],'Bootstrap baseline changed')
    boundaries={}
    for role,item in plan['services'].items():
        current=baseline[role]
        need(current['containerId']==item['containerId'] and current['imageId']==item['previousImage'] and
             current['running'] is True and current['paused'] is False and
             current['configurationSha256']==item['configurationSha256'] and
             current['composeFiles']==item['composeFiles'] and current['composeOrder']==item['composeOrder'],'Current worker differs from approved version')
        boundaries[role]=source_boundary(role,io.source(role),item['sourceSha256'])
    io.verify_archive_and_images(plan['archive'],plan['services'])
    proofs={}
    pause_attempts=[]
    try:
        for role,item in plan['services'].items():
            io.authority(ticket,'worker-bootstrap-requested')
            journal('pause-requested',{'service':role,'containerId':item['containerId']})
            pause_attempts.append(role)
            io.pause(item['containerId'])
            before=io.frozen_observation(role)
            stack=io.stack(before['pid'])
            after=io.frozen_observation(role)
            proofs[role]=verify_frozen(boundaries[role],before,after,stack,item['previousImage'])
            journal('idle-frozen-verified',proofs[role])
        counts=io.readonly_counts()
        need(counts=={'schema':'0019_image_edits','payments':0,'refunds':0,'mail':0,'try_on':0},
             'Unknown external outcome: keep frozen and require reviewed recovery')
    except Exception:
        journal('pre-replacement-check-failed',{'pauseAttempts':pause_attempts,'terminationAttempted':False})
        io.restore_unchanged_originals(baseline,pause_attempts,ticket,journal)
        journal('originals-restored-after-precheck',{'terminationAttempted':False,'sharedLockRetained':True})
        raise
    journal('all-workers-frozen',{'proofSha256':digest(proofs),'countsSha256':digest(counts)})
    results={}
    for role,item in plan['services'].items():
        io.authority(ticket,'worker-bootstrap-requested')
        # Re-read both frozen process and source immediately before termination.
        before=io.frozen_observation(role);stack=io.stack(before['pid']);after=io.frozen_observation(role)
        verify_frozen(boundaries[role],before,after,stack,item['previousImage'])
        need(before['containerId']==item['containerId'],'Original container replaced while frozen')
        journal('fence-initialize-requested',{'service':role,'imageId':item['candidateImage']})
        io.initialize_paused(compiled['services'][role],ticket)
        journal('idle-termination-requested',{'service':role,'containerId':item['containerId']})
        # Docker 25.0.16 queues SIGKILL before thaw and marks manually stopped.
        # Never unpause the old application before sending this exact signal.
        io.kill_frozen(item['containerId'])
        io.verify_stopped(item['containerId'])
        journal('replacement-requested',{'service':role,'imageId':item['candidateImage']})
        io.replace(role,item,compiled['services'][role]['override'])
        result=io.verify_paused_replacement(role,item,compiled['services'][role],ticket)
        need(result['imageId']==item['candidateImage'] and result['pausedClaims'] is True and
             result['activeWork']==0 and result['uncertainWork']==0 and result['configurationVerified'] is True,
             'Replacement verification failed; do not resume')
        results[role]=result;journal('replacement-verified',dict(service=role,**result))
    io.verify_api_unchanged(baseline)
    return {'ticket':ticket,'services':results,'stagedPaused':True,'resumed':False,
            'sharedLockRetained':True,'fullAcceptanceComplete':False}


def resume(plan,io,journal,acceptance,now):
    compiled=compile_plan(plan,now);ticket=compiled['ticket']
    exact(acceptance,'ticket sourceCommit passed reportSha256')
    need(acceptance['ticket']==ticket and acceptance['sourceCommit']==plan['sourceCommit'] and
         acceptance['passed'] is True and sha(acceptance['reportSha256']),'Missing exact accepted batch')
    io.verify_cloud_acceptance(ticket,acceptance['reportSha256'])
    results={}
    for role,item in plan['services'].items():
        io.authority(ticket,'worker-bootstrap-accepted')
        journal('resume-requested',{'service':role,'evidence':acceptance['reportSha256']})
        io.resume_fence(role,item['candidateImage'],ticket,acceptance['reportSha256'])
        results[role]=io.verify_resumed(role,item['candidateImage'],ticket)
        need(results[role]['running'] is True and results[role]['pausedClaims'] is False and
             results[role]['uncertainWork']==0,'Worker resume not verified; retain lock')
    journal('all-workers-resumed',{'reportSha256':digest(results)})
    return {'ticket':ticket,'resumeVerified':True,'services':results,'sharedLockRetained':True}
