import base64
import copy
import json
import socket
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
import host_github as subject
from common import Stop
from shared_store import blob_sha


class HostGitHubTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.dumps({'authority': 'github', 'enabled': True,
                              'macPublisherEnabled': False, 'active': None}).encode()
        self.ref = {'ref': 'refs/heads/cd/state', 'object': {'type': 'commit', 'sha': 'a' * 40}}
        self.file = {'type': 'file', 'path': subject.STATE, 'encoding': 'base64',
                     'content': base64.b64encode(self.raw).decode(), 'size': len(self.raw),
                     'sha': blob_sha(self.raw)}

    def transport(self, final=None):
        return Mock(side_effect=[self.ref, self.file, final or self.ref])

    def test_pins_commit_checks_hash_and_rereads_branch(self):
        get = self.transport()
        state, proof = subject.read_authority(get, Mock(side_effect=[100, 102]))
        self.assertIsNone(state['active'])
        self.assertEqual(proof['revision'], 'a' * 40)
        self.assertEqual([x.args[0] for x in get.call_args_list], [subject.REF,
            subject.PREFIX + 'contents/' + subject.STATE + '?ref=' + 'a' * 40, subject.REF])

    def test_concurrent_state_change_rejected_without_retry(self):
        final = copy.deepcopy(self.ref); final['object']['sha'] = 'b' * 40
        get = self.transport(final)
        with self.assertRaises(Stop): subject.read_authority(get, lambda: 100)
        self.assertEqual(get.call_count, 3)

    def test_initial_worker_read_restarts_once_only_for_state_race(self):
        import worker_executor
        moved=copy.deepcopy(self.ref);moved['object']['sha']='b'*40
        get=Mock(side_effect=[self.ref,self.file,moved,moved,self.file,moved])
        state,proof=worker_executor.read_initial_authority(get)
        self.assertEqual(proof['revision'],'b'*40)
        self.assertEqual(get.call_count,6)
        with patch.object(worker_executor,'read_authority',side_effect=subject.AuthorityChanged('moved')) as read:
            with self.assertRaises(subject.AuthorityChanged):worker_executor.read_initial_authority(get)
            self.assertEqual(read.call_count,2)
        with patch.object(worker_executor,'read_authority',side_effect=Stop('corrupt')) as read:
            with self.assertRaises(Stop):worker_executor.read_initial_authority(get)
            self.assertEqual(read.call_count,1)

    def test_executor_error_location_does_not_export_error_values(self):
        import worker_executor,io
        output=io.StringIO()
        with patch('sys.argv',['worker_executor','--ticket','a'*64]),patch.object(worker_executor,'execute',side_effect=ValueError('private-value')),patch('sys.stderr',output):
            self.assertEqual(worker_executor.main(),1)
        self.assertIn('"errorType": "ValueError"',output.getvalue())
        self.assertNotIn('private-value',output.getvalue())

    def test_corrupt_content_and_wrong_path_rejected(self):
        for field, bad in [('sha', '0' * 40), ('path', 'untrusted.json'), ('size', 0), ('type', 'symlink')]:
            with self.subTest(field=field):
                file = dict(self.file, **{field: bad})
                get = Mock(side_effect=[self.ref, file])
                with self.assertRaises(Stop): subject.read_authority(get, lambda: 100)
                self.assertEqual(get.call_count, 2)

    def test_stale_response_and_clock_reversal_rejected(self):
        for end in (131, 99):
            with self.assertRaises(Stop):
                subject.read_authority(self.transport(), Mock(side_effect=[100, end]))

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaises(Stop):
            json.loads('{"active":null,"active":{}}', object_pairs_hook=subject.unique_object)

    def test_allowlist_prevents_token_forwarding_or_write(self):
        reader = subject.GitHubReader('synthetic_token')
        reader._opener = Mock()
        for path in ('https://attacker.invalid', subject.PREFIX + 'contents/secret',
                     subject.REF + '?redirect=https://attacker.invalid'):
            with self.assertRaises(Stop): reader(path)
        reader._opener.open.assert_not_called()

    def test_https_no_proxy_no_redirect_no_credentials_in_error(self):
        reader = subject.GitHubReader('synthetic_token')
        self.assertTrue(any(isinstance(x, subject.NoRedirect) for x in reader._opener.handlers))
        self.assertFalse(any(isinstance(x, subject.urllib.request.ProxyHandler) and x.proxies
                             for x in reader._opener.handlers))
        response = Mock(status=200)
        response.geturl.return_value = subject.API + subject.REF
        response.read.return_value = json.dumps(self.ref).encode()
        context = Mock(); context.__enter__ = Mock(return_value=response)
        context.__exit__ = Mock(return_value=False)
        reader._opener = Mock(); reader._opener.open.return_value = context
        self.assertEqual(reader(subject.REF), self.ref)
        request = reader._opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), 'GET')
        self.assertIsNone(request.data)
        reader._opener.open.side_effect = subject.urllib.error.URLError('synthetic_token')
        with self.assertRaises(RuntimeError) as error: reader(subject.REF)
        self.assertNotIn('synthetic_token', str(error.exception))

    def test_no_lock_cannot_authorize_execution(self):
        with self.assertRaises((Stop, KeyError)):
            subject.verify_execution({}, self.transport(), lambda: 100)

    def test_deploy_key_transport_pins_host_and_fetches_only_state_branch(self):
        def done(raw): return SimpleNamespace(returncode=0, stdout=raw, stderr=b'')
        run = Mock(side_effect=[done(b'a'*40+b'\trefs/heads/cd/state\n'), done(b''), done(b''),
            done(b'a'*40+b'\n'), done(('100644 blob '+blob_sha(self.raw)+'\t'+subject.STATE+'\n').encode()),
            done(self.raw), done(b'a'*40+b'\trefs/heads/cd/state\n')])
        with patch.object(subject, 'protected_ssh_files'):
            state, proof = subject.read_authority(subject.HostGitReader(run), lambda: 100)
        self.assertIsNone(state['active'])
        self.assertEqual(proof['revision'], 'a'*40)
        fetch = [call for call in run.call_args_list if 'fetch' in call.args[0]]
        self.assertEqual(len(fetch), 1)
        self.assertEqual(fetch[0].args[0][-1], 'refs/heads/cd/state')
        for call in run.call_args_list:
            env = call.kwargs['env']
            self.assertEqual(env['GIT_ALLOW_PROTOCOL'], 'ssh')
            self.assertIn('StrictHostKeyChecking=yes', env['GIT_SSH_COMMAND'])
            self.assertIn('IdentitiesOnly=yes', env['GIT_SSH_COMMAND'])
            self.assertNotIn('GH_TOKEN', env)
            self.assertNotIn('shell', call.kwargs)

    def test_deploy_key_missing_stops_before_any_command(self):
        run = Mock()
        with patch.object(subject, 'protected_ssh_files', side_effect=Stop('missing key')):
            with self.assertRaises(Stop): subject.HostGitReader(run)
        run.assert_not_called()

    def test_deploy_key_fetch_race_stops_before_reading_state(self):
        def done(raw): return SimpleNamespace(returncode=0, stdout=raw, stderr=b'')
        run = Mock(side_effect=[done(b''), done(b''), done(b'b'*40+b'\n')])
        with patch.object(subject, 'protected_ssh_files'):
            reader = subject.HostGitReader(run)
        with self.assertRaises(Stop):
            reader(subject.PREFIX+'contents/'+subject.STATE+'?ref='+'a'*40)
        self.assertFalse(any('show' in call.args[0] for call in run.call_args_list))


if __name__ == '__main__':
    with patch.object(socket.socket, 'connect', side_effect=AssertionError('network forbidden')):
        unittest.main()
