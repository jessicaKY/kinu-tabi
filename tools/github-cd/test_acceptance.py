import copy
import hashlib
import io
import json
import unittest
import urllib.error
from unittest.mock import Mock, patch

from adapters import ARCHIVE_ID, ARCHIVE_REPO, Adapters, InspectRedirect
from cloud import validate_release_report
from core import DOMAINS, ORIGINS, Stop
import test_cloud as transaction_fixtures


class FocusedAcceptance(unittest.TestCase):
    def setUp(self):
        self.adapter = Adapters('.', {}, '.', '.')
        self.data = {'index.html': b'page', 'assets/main.js': b'code'}
        self.candidate = dict(sourceCommit='b'*40, deployment='dpl_'+'N'*24,
            files={p: dict(bytes=len(b), sha256=hashlib.sha256(b).hexdigest()) for p,b in self.data.items()},
            routes=['/looks', '/booking', '/booking'], schema='0019_image_edits')
        self.aliases = {d: self.candidate['deployment'] for d in DOMAINS}

    def asset(self, origin, path, size):
        if path == 'api/health':
            return json.dumps({'data': {'schemaVersion': self.candidate['schema'], 'database': 'connected'}}).encode()
        return self.data.get(path, self.data['index.html'])

    def report(self, asset=None, aliases=None, redirect=None):
        with patch.object(self.adapter, 'asset', side_effect=asset or self.asset) as calls, \
             patch.object(self.adapter, 'check_redirect', side_effect=redirect) as redirects:
            report = self.adapter.check_four(self.candidate, self.aliases if aliases is None else aliases)
        return report, calls, redirects

    def test_full_download_only_on_canonical_origin(self):
        report, calls, redirects = self.report()
        validate_release_report(report, self.candidate)
        observed = [c.args[:2] for c in calls.call_args_list]
        self.assertCountEqual(observed, [(ORIGINS[0], p) for p in self.data] +
            [(ORIGINS[0], 'looks'), (ORIGINS[0], 'booking'),
             (ORIGINS[0], 'api/health'), (ORIGINS[2], 'api/health')])
        self.assertFalse(any(o == ORIGINS[1] for o,p in observed))
        self.assertEqual([p for o,p in observed if o == ORIGINS[2]], ['api/health'])
        redirects.assert_called_once_with()
        self.assertNotIn('buildFilesMatched', report['entries'][1])
        self.assertNotIn('buildFilesMatched', report['entries'][2])

    def test_canonical_corruption_fails_but_other_tasks_finish(self):
        def corrupt(origin, path, size):
            return b'bad' if path == 'assets/main.js' else self.asset(origin,path,size)
        report,calls,redirects = self.report(asset=corrupt)
        self.assertFalse(report['passed'])
        self.assertIn(('file','assets/main.js'), report['failures'])
        self.assertEqual(calls.call_count, 6)
        redirects.assert_called_once_with()
        with self.assertRaises(Stop): validate_release_report(report, self.candidate)

    def test_changed_route_is_not_hidden_by_looks_success(self):
        def route(origin, path, size):
            return b'wrong route' if path == 'booking' else self.asset(origin,path,size)
        report,_,_ = self.report(asset=route)
        self.assertEqual(report['entries'][0]['routesVerified'], ['/looks'])
        with self.assertRaises(Stop): validate_release_report(report, self.candidate)

    def test_each_api_failure_is_required(self):
        for broken in (ORIGINS[0],ORIGINS[2]):
            def unhealthy(origin,path,size):
                if origin == broken and path == 'api/health':
                    return b'{"database":"disconnected","schemaVersion":"wrong"}'
                return self.asset(origin,path,size)
            with self.subTest(origin=broken):
                report,_,_ = self.report(asset=unhealthy)
                with self.assertRaises(Stop): validate_release_report(report,self.candidate)

    def test_alias_drift_does_not_fall_back_to_downloads(self):
        for aliases in ({},dict(self.aliases, **{DOMAINS[1]:'dpl_'+'X'*24})):
            report,calls,_ = self.report(aliases=aliases)
            self.assertFalse(report['entries'][1]['deploymentMatched'])
            self.assertFalse(any(c.args[0] == ORIGINS[1] for c in calls.call_args_list))
            with self.assertRaises(Stop): validate_release_report(report,self.candidate)

    def test_redirect_failure_does_not_expose_exception_or_complete(self):
        report,_,_ = self.report(redirect=RuntimeError('private diagnostic'))
        self.assertNotIn('private diagnostic', json.dumps(report))
        self.assertFalse(report['entries'][2]['redirectVerified'])
        with self.assertRaises(Stop): validate_release_report(report,self.candidate)

    def test_incomplete_or_forged_success_reports_are_rejected(self):
        report,_,_ = self.report()
        mutations = [lambda r:r.pop('verificationVersion'), lambda r:r.update(sourceCommit='c'*40),
            lambda r:r.update(failures=[['route','booking']]), lambda r:r['entries'].pop(),
            lambda r:r['entries'].__setitem__(1,copy.deepcopy(r['entries'][0])),
            lambda r:r['entries'][0].update(buildFilesMatched=True),
            lambda r:r['entries'][0].update(routesVerified=['/looks']),
            lambda r:r['entries'][0].update(apiHealthy=False),
            lambda r:r['entries'][1].update(deployment='dpl_'+'X'*24),
            lambda r:r['entries'][1].update(deploymentMatched=False),
            lambda r:r['entries'][2].update(redirectVerified=False),
            lambda r:r['entries'][2].update(redirectPath='/looks'),
            lambda r:r['entries'][2].update(schema='wrong')]
        for change in mutations:
            altered=copy.deepcopy(report);change(altered)
            with self.subTest(change=change),self.assertRaises(Stop):
                validate_release_report(altered,self.candidate)

    def test_failure_retains_lock_and_inspection_never_promotes_twice(self):
        fixture=transaction_fixtures.Transactions();fixture.setUp()
        ticket=fixture.ready();fixture.cd.publish(ticket,dict(fixture.run,id=101))
        good=fixture.api.check_four
        def incomplete(request, aliases):
            report=good(request,aliases);report['entries'][1]['deployment']='wrong';return report
        with patch.object(fixture.api,'check_four',side_effect=incomplete),self.assertRaises(Stop):
            fixture.cd.finish(ticket)
        self.assertEqual(fixture.store.value['active']['phase'],'promotion-requested')
        self.assertTrue(fixture.store.value['published']['recoveryRequired'])
        fixture.cd.finish(ticket)
        self.assertEqual(fixture.api.count,1)
        self.assertFalse(fixture.store.value['history'][0]['report']['local5173']['testedThisRun'])


class RedirectTransport(unittest.TestCase):
    def test_exact_307_preserves_path_and_query_without_following(self):
        body=io.BytesIO(b'ignored')
        error=urllib.error.HTTPError('https://43.213.13.28/looks?cd-check=redirect',307,'redirect',
            {'Location':'https://'+DOMAINS[0]+'/looks?cd-check=redirect'},body)
        opener=Mock();opener.open.side_effect=error
        with patch('adapters.urllib.request.build_opener',return_value=opener) as build:
            Adapters('.',{},'.','.').check_redirect()
        opener.open.assert_called_once_with('https://43.213.13.28/looks?cd-check=redirect',timeout=30)
        self.assertTrue(any(isinstance(h,InspectRedirect) for h in build.call_args.args))
        self.assertTrue(body.closed)

    def test_wrong_status_host_path_or_query_are_rejected(self):
        for status,target in [(302,'https://'+DOMAINS[0]+'/looks?cd-check=redirect'),
            (307,'https://evil.example/looks?cd-check=redirect'),
            (307,'https://'+DOMAINS[0]+'/looks'),(307,'https://'+DOMAINS[0]+'/?cd-check=redirect')]:
            opener=Mock();opener.open.side_effect=urllib.error.HTTPError('unused',status,'redirect',{'Location':target},io.BytesIO())
            with self.subTest(status=status,target=target),patch('adapters.urllib.request.build_opener',return_value=opener),self.assertRaises(Stop):
                Adapters('.',{},'.','.').check_redirect()

    def test_success_without_redirect_or_transport_error_are_rejected(self):
        for error in (None,urllib.error.URLError('TLS or network failure')):
            opener=Mock()
            if error:opener.open.side_effect=error
            else:opener.open.return_value.__enter__=Mock(return_value=Mock());opener.open.return_value.__exit__=Mock(return_value=False)
            with patch('adapters.urllib.request.build_opener',return_value=opener),self.assertRaises((Stop,urllib.error.URLError)):
                Adapters('.',{},'.','.').check_redirect()


if __name__ == '__main__': unittest.main()


class ReleaseArchive(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.adapter = Adapters(self.root, {}, self.root/'unused', self.root)
        self.adapter.token = lambda name: 'test-token-not-real'
        self.candidate = dict(sourceCommit='b'*40, deployment='dpl_'+'N'*24,
            files={'index.html': {'bytes':4, 'sha256':hashlib.sha256(b'page').hexdigest()}},
            routes=['/looks'], schema='0019_image_edits')
        self.run = {'id':101, 'attempt':1}
        self.location = self.adapter.archive_location(self.root/'cd-output')
        (self.location/'files').mkdir()
        (self.location/'files/index.html').write_bytes(b'page')
        self.calls = []
        self.raw = None

    def transport(self, tail, body=None, binary=None):
        self.calls.append((tail, body, binary is not None))
        if tail == 'releases':
            return dict(id=12, tag_name=body['tag_name'], draft=False, body=body['body'], target_commitish=body['target_commitish'])
        self.raw = binary
        return dict(id=34, state='uploaded', name=tail.split('name=')[1],
                    digest='sha256:'+hashlib.sha256(binary).hexdigest(), size=len(binary))

    def save(self):
        repository = json.dumps(dict(private=True,id=ARCHIVE_ID,full_name=ARCHIVE_REPO)).encode()
        with patch('adapters.request', return_value=repository), \
             patch.object(self.adapter,'release_api',side_effect=self.transport), \
             patch.object(self.adapter,'release_bytes',side_effect=lambda i,n:self.raw):
            return self.adapter.archive_release(self.run,self.candidate,self.location)

    def test_full_archive_round_trip_does_not_enter_actions_output(self):
        result=self.save()
        self.assertEqual(result['backend'],'github-release')
        self.assertEqual(len(self.calls),2)
        self.assertIsNone(result['expires_at'])
        self.assertFalse((self.root/'cd-output').exists())
        self.assertTrue(self.adapter.verify_release_zip(self.raw,self.candidate))
        self.assertEqual(self.calls[0][1]['make_latest'],'false')

    def test_archive_privacy_and_identity_must_both_match(self):
        for private, name, identifier in [(False, ARCHIVE_REPO, ARCHIVE_ID),
                                           (True, 'other/repository', ARCHIVE_ID),
                                           (True, ARCHIVE_REPO, 1)]:
            metadata = dict(private=private, id=identifier, full_name=name)
            with self.subTest(metadata=metadata), patch('adapters.request', return_value=json.dumps(metadata).encode()), self.assertRaises(Stop):
                self.adapter.verify_archive_repository()

    def test_local_file_tampering_stops_before_upload(self):
        (self.location/'files/index.html').write_bytes(b'evil')
        with self.assertRaises(Stop):self.save()
        self.assertEqual(self.calls,[])

    def test_download_corruption_prevents_ready(self):
        repository=json.dumps(dict(private=True,id=ARCHIVE_ID,full_name=ARCHIVE_REPO)).encode()
        with patch('adapters.request',return_value=repository), \
             patch.object(self.adapter,'release_api',side_effect=self.transport), \
             patch.object(self.adapter,'release_bytes',return_value=b'bad'), self.assertRaises(Stop):
            self.adapter.archive_release(self.run,self.candidate,self.location)
        self.assertEqual(len(self.calls),2)

    def test_public_repository_blocks_transmission(self):
        with patch('adapters.request',return_value=b'{"private":false,"id":1410039264,"full_name":"jessicaKY/kinu-tabi"}'), \
             patch.object(self.adapter,'release_api') as send, self.assertRaises(Stop):
            self.adapter.archive_release(self.run,self.candidate,self.location)
        send.assert_not_called()

    def test_upload_response_loss_is_not_retried(self):
        def lose(tail,body=None,binary=None):
            value=self.transport(tail,body,binary)
            if binary is not None:raise TimeoutError('response lost')
            return value
        repository=json.dumps(dict(private=True,id=ARCHIVE_ID,full_name=ARCHIVE_REPO)).encode()
        with patch('adapters.request',return_value=repository), \
             patch.object(self.adapter,'release_api',side_effect=lose), self.assertRaises(TimeoutError):
            self.adapter.archive_release(self.run,self.candidate,self.location)
        self.assertEqual(len(self.calls),2)

    def test_redirect_drops_credential_and_refuses_other_hosts(self):
        from email.message import Message
        for host,allowed in [('release-assets.githubusercontent.com',True),('github.com.evil.example',False)]:
            headers=Message();headers['Location']='https://'+host+'/asset?signature=private'
            response=urllib.error.HTTPError('https://api.github.com',302,'redirect',headers,io.BytesIO())
            opener=Mock();opener.open.side_effect=response
            with patch('adapters.urllib.request.build_opener',return_value=opener),patch('adapters.request',return_value=b'zip') as download:
                if allowed:
                    self.assertEqual(self.adapter.release_bytes(1,100),b'zip')
                    self.assertEqual(download.call_args.kwargs,{'limit':100})
                    self.assertEqual(len(download.call_args.args),1)
                else:
                    with self.assertRaises(Stop):self.adapter.release_bytes(1,100)
                    download.assert_not_called()

    def test_archive_api_refuses_delete_and_unrelated_paths(self):
        for tail in ('releases/1','git/refs/heads/main','releases/1/assets?name=secrets.zip'):
            with self.subTest(tail=tail),patch('adapters.request') as send,self.assertRaises(Stop):
                self.adapter.release_api(tail,body={})
            send.assert_not_called()

    def test_promotion_rejects_replaced_archive_and_preserves_lock(self):
        fixture=transaction_fixtures.Transactions();fixture.setUp()
        ticket=fixture.ready()
        fixture.api.archive_ready=lambda *args:{'id':999,'digest':'sha256:'+'a'*64}
        with self.assertRaises(Stop):fixture.cd.publish(ticket,dict(fixture.run,id=102))
        self.assertEqual(fixture.api.count,0)
        self.assertEqual(fixture.store.value['active']['phase'],'prepared')

    def test_receipt_reservation_preserves_original_80_percent_limit(self):
        from cloud import validate_quota
        validate_quota(dict(transaction_fixtures.quota(),githubStorageUsedGB=.341094264),1000)
        with self.assertRaises(Stop):
            validate_quota(dict(transaction_fixtures.quota(),githubStorageUsedGB=.395),1000)
