"""Fixed reviewed manifest reads; mutations and unrelated paths remain denied."""
import unittest
from github_transport import check_request
from common import Stop

PREFIX='/repos/jessicaKY/kinu-tabi/contents/tools/github-services/sandbox-release-20261210/artifacts/'
COMMIT='fd1ad47438ad505aabb49554d0f4060c676c6b4c'
class FixedManifestTests(unittest.TestCase):
    def test_exact_reviewed_manifests_readable(self):
        for role in ('api','payment-reconcile'):
            check_request('GET',PREFIX+role+'/manifest.json?ref='+COMMIT,None)
    def test_other_roles_and_files_remain_denied(self):
        for tail in ('other/manifest.json','api/source-map.json','api/../api/manifest.json'):
            with self.assertRaises(Stop):check_request('GET',PREFIX+tail+'?ref='+COMMIT,None)
    def test_other_revisions_and_query_variants_denied(self):
        for ref in ('a'*40,'main',COMMIT+'&extra=1'):
            with self.assertRaises(Stop):check_request('GET',PREFIX+'api/manifest.json?ref='+ref,None)
    def test_no_mutations_or_other_repository(self):
        url=PREFIX+'api/manifest.json?ref='+COMMIT
        for method in ('PUT','POST','DELETE'):
            with self.assertRaises(Stop):check_request(method,url,{'content':'placeholder'})
        with self.assertRaises(Stop):check_request('GET',url.replace('/kinu-tabi/','/other/'),None)
if __name__=='__main__':unittest.main()
