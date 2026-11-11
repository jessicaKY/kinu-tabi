import base64
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bootstrap import activate, OWNER
from core import canonical, Stop


class Cutover(unittest.TestCase):
    def test_local_writes_disabled_before_remote_enable_and_lock_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); directory=root/'.kinu-release'; (directory/'active').mkdir(parents=True)
            lock={'owner':OWNER,'candidate':'b'*40,'publicationStarted':True}
            published={'sourceCommit':'a'*40}
            (directory/'active/owner.json').write_text(json.dumps(lock))
            (directory/'published.json').write_text(json.dumps(published))
            state={'legacyLock':lock,'published':published,'enabled':False,'active':None,'initialValidationSource':'b'*40}
            remote={'type':'file','path':'release-state/frontend.json','sha':'c'*40,'content':base64.b64encode(canonical(state)).decode()}
            calls=[]
            def api(endpoint,body=None):
                calls.append((endpoint,body))
                if 'git/ref' in endpoint:return {'object':{'sha':'b'*40}}
                if body is not None:
                    self.assertTrue((directory/'github-authority.json').exists())
                    remote['content']=body['content'];remote['sha']='d'*40
                    return {'content':{'sha':'d'*40}}
                return copy.deepcopy(remote)
            with patch('bootstrap.api',side_effect=api):
                self.assertTrue(activate(root,state)['activated'])
            self.assertEqual(sum(body is not None for _,body in calls),1)
            self.assertEqual(json.loads((directory/'active/owner.json').read_text()),lock)

    def test_remote_enable_error_keeps_local_writes_disabled(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); directory=root/'.kinu-release'; (directory/'active').mkdir(parents=True)
            lock={'owner':OWNER};published={'sourceCommit':'a'*40}
            (directory/'active/owner.json').write_text(json.dumps(lock));(directory/'published.json').write_text(json.dumps(published))
            state={'legacyLock':lock,'published':published,'enabled':False,'active':None,'initialValidationSource':'b'*40}
            remote={'type':'file','path':'release-state/frontend.json','sha':'c'*40,'content':base64.b64encode(canonical(state)).decode()}
            def api(endpoint,body=None):
                if body is not None:raise Stop('unknown write outcome')
                if 'git/ref' in endpoint:return {'object':{'sha':'b'*40}}
                return remote
            with patch('bootstrap.api',side_effect=api),self.assertRaises(Stop):activate(root,state)
            self.assertTrue((directory/'github-authority.json').exists())
            self.assertTrue((directory/'active/owner.json').exists())


if __name__=='__main__':unittest.main()
