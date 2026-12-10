import unittest
from common import Stop
from github_transport import check_request
from shared_store import PREFIX,STATE

class Tests(unittest.TestCase):
    def test_api_manifest_read_requires_exact_path_and_immutable_commit(self):
        path=PREFIX+'contents/tools/github-services/api-release/artifacts/manifest.json'
        check_request('GET',path+'?ref='+'a'*40,None)
        for bad in (path+'?ref=main',path+'?ref=cd/state',
                    path.replace('manifest.json','other.json')+'?ref='+'a'*40):
            with self.subTest(path=bad),self.assertRaises(Stop):check_request('GET',bad,None)
        with self.assertRaises(Stop):
            check_request('PUT',path,{'branch':'cd/state','content':'x'})

    def test_state_cas_and_create_only_evidence_are_allowed(self):
        check_request('PUT',PREFIX+'contents/'+STATE,{'branch':'cd/state','sha':'a'*40,'content':'encoded','message':'transition'})
        check_request('PUT',PREFIX+'contents/release-state/service-evidence/'+'a'*64+'.json',{'branch':'cd/state','content':'encoded','message':'proof'})

    def test_no_main_workflow_secret_or_cross_repo_write(self):
        for path,body in [('contents/'+STATE,{'branch':'main','content':'x'}),
                         ('contents/.github/workflows/services-cd.yml',{'branch':'cd/state','content':'x'}),
                         ('git/refs/heads/main',{'sha':'a'*40,'force':False}),
                         ('contents/release-state/service-evidence/'+'a'*64+'.json',{'branch':'cd/state','content':'x','sha':'b'*40})]:
            with self.subTest(path=path),self.assertRaises(Stop):check_request('PUT',PREFIX+path,body)
        with self.assertRaises(Stop):check_request('GET','/repos/other/repo/contents/a',None)

    def test_no_force_update_or_extra_archive_path(self):
        with self.assertRaises(Stop):check_request('PATCH',PREFIX+'git/refs/heads/cd/state',{'sha':'a'*40,'force':True})
        with self.assertRaises(Stop):check_request('POST',PREFIX+'git/trees',{'base_tree':'a'*40,'tree':[
            {'path':'product.py','mode':'100644','type':'blob','content':'x'}]})

if __name__=='__main__':unittest.main()


class RoutineManifestTests(__import__('unittest').TestCase):
    def test_new_manifest_reads_stay_pinned_and_read_only(self):
        from github_transport import check_request
        from shared_store import PREFIX
        paths=['tools/github-services/'+kind+'/artifacts/manifest.json' for kind in ('worker-release','mcp-release')]
        paths+=['release-state/records/'+'a'*64+'/manifest.json']
        for path in paths:
            fixed=PREFIX+'contents/'+path+'?ref='+'b'*40
            check_request('GET',fixed,None)
            with self.assertRaises(ValueError):check_request('GET',PREFIX+'contents/'+path+'?ref=main',None)
            with self.assertRaises(ValueError):check_request('PUT',fixed,{'branch':'cd/state','content':'anything'})
        with self.assertRaises(ValueError):check_request('GET',PREFIX+'contents/release-state/records/'+'a'*64+'/private.json?ref='+'b'*40,None)


class FailureMetadataTests(unittest.TestCase):
    def test_provider_http_error_body_is_never_exposed_and_put_is_not_retried(self):
        import io,urllib.error
        from unittest.mock import patch,MagicMock
        from github_transport import GithubAPI,GithubFailure
        opener=MagicMock()
        opener.open.side_effect=urllib.error.HTTPError('https://api.github.com',403,
            'PRIVATE_PROVIDER_DETAIL',{},io.BytesIO(b'PRIVATE_RESPONSE_DETAIL'))
        with patch('github_transport.urllib.request.build_opener',return_value=opener):
            with self.assertRaises(GithubFailure) as caught:
                GithubAPI('placeholder-not-a-credential')('PUT',PREFIX+'contents/'+STATE,
                    {'branch':'cd/state','sha':'a'*40,'content':'placeholder'})
        self.assertEqual(caught.exception.status,403)
        self.assertEqual(caught.exception.resource,'state')
        self.assertNotIn('PRIVATE',str(caught.exception))
        self.assertEqual(opener.open.call_count,1)
