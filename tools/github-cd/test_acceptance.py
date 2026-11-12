import copy
import hashlib
import io
import json
import unittest
import urllib.error
from unittest.mock import Mock, patch

from adapters import Adapters, InspectRedirect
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
