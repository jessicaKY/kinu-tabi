"""One-time bootstrap idle proof for unfenced legacy workers.

A sampled idle count is not a fence. Caller must first freeze the entire pinned
container, then read its single Python thread while it remains frozen. Only the
hash-matched main loop's final sleep is accepted. This module never sends signals,
changes containers, resumes work, or infers an idle state from database counts.
"""
import ast
import hashlib
from pathlib import PurePosixPath

from common import need, digest, sha, exact

ROLES={'hold-expiry':'app/expire_holds.py','payment-reconcile':'app/reconcile_payments.py',
       'lifecycle-worker':'app/lifecycle_worker.py','try-on-worker':'app/try_on_worker.py'}


def source_boundary(service,source,expected_hash):
    need(service in ROLES and isinstance(source,bytes) and sha(expected_hash) and
         hashlib.sha256(source).hexdigest()==expected_hash,'Legacy source hash mismatch')
    tree=ast.parse(source)
    mains=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main']
    need(len(mains)==1,'Legacy main entrypoint is ambiguous')
    loops=[n for n in mains[0].body if isinstance(n,ast.While) and
           isinstance(n.test,ast.Constant) and n.test.value is True]
    need(len(loops)==1 and loops[0].body,'Legacy loop is ambiguous')
    tail=loops[0].body[-1]
    need(isinstance(tail,ast.Expr) and isinstance(tail.value,ast.Call) and
         ast.unparse(tail.value.func)=='time.sleep' and tail.lineno==tail.end_lineno,
         'Legacy loop has no unambiguous final sleep')
    return {'service':service,'sourceSha256':expected_hash,'filename':'/app/'+ROLES[service],
            'function':'main','line':tail.lineno,'noCodeExecuted':True}


def verify_frozen(boundary, before, after, stacks, expected_image):
    """before/after come from independent Docker inspect reads around py-spy.

taskCount and childCount must come from procfs while the cgroup remains frozen.
The raw stack contains only frame metadata: locals must be absent/null.
"""
    exact(boundary,'service sourceSha256 filename function line noCodeExecuted')
    need(boundary['service'] in ROLES and boundary['filename']=='/app/'+ROLES[boundary['service']] and
         boundary['function']=='main' and type(boundary['line'])is int and boundary['line']>0 and
         sha(boundary['sourceSha256']) and boundary['noCodeExecuted'] is True,'Unreviewed legacy boundary')
    fields='containerId imageId running paused pid startedAt restarts taskCount childCount sourceSha256'
    exact(before,fields);exact(after,fields)
    need(before==after and before['running'] is True and before['paused'] is True and
         sha(before['containerId']) and before['imageId']==expected_image and
         before['sourceSha256']==boundary['sourceSha256'] and type(before['pid'])is int and before['pid']>1 and
         type(before['taskCount'])is int and before['taskCount']==1 and before['childCount']==0,
         'Pinned container not continuously frozen or has extra processes/threads')
    need(isinstance(stacks,list) and len(stacks)==1,'Python thread set is ambiguous')
    stack=stacks[0]
    need(stack.get('pid')==before['pid'] and stack.get('owns_gil') is False and
         stack.get('process_info') is None,'Stack identity or interpreter state is not idle')
    frames=stack.get('frames')
    need(isinstance(frames,list) and 1<=len(frames)<=8 and
         all(frame.get('locals') is None for frame in frames),'Unexpected stack or local variable capture')
    top=frames[0]
    need(top.get('name')==boundary['function'] and top.get('filename')==boundary['filename'] and
         top.get('line')==boundary['line'],'Worker is inside business work, not its final idle sleep')
    # Outer frames may only be this module entry or Python's module runner.
    for frame in frames[1:]:
        need((frame.get('filename')==boundary['filename'] and frame.get('name')=='<module>') or
             (frame.get('filename') in ('<frozen runpy>','/usr/local/lib/python3.13/runpy.py') and
              frame.get('name') in ('_run_code','_run_module_as_main')),'Unexpected caller outside fixed entrypoint')
    return {'service':boundary['service'],'containerId':before['containerId'],'imageId':expected_image,
            'frozenAtVerifiedIdleBoundary':True,'sourceSha256':boundary['sourceSha256'],
            'observationSha256':digest({'boundary':boundary,'before':before,'after':after,'stack':stacks}),
            'databaseUncertaintyChecked':False,'replacementAuthorized':False}
