"""Validate one final batch report with the approved per-entry evidence modes.

This validates trusted collector receipts; it does not manufacture live evidence.
The canonical site is tested once. The alias is platform-only, AWS is a single
no-follow redirect plus direct API, and unchanged local 5173 inherits evidence.
"""
from common import need, exact, sha

ORIGINS = ('https://www.jessicakylin.com', 'https://kinu-tabi.vercel.app',
           'https://43.213.13.28', 'http://127.0.0.1:5173')


def validate(facts):
    exact(facts, 'verificationVersion passed sourceArchived artifactsArchived resumeVerified '
                'unchangedBusinessEvidenceReused entries')
    need(type(facts['verificationVersion']) is int and facts['verificationVersion'] == 2,
         '必須使用精簡入口驗收第二版，不接受舊三入口全檔報告')
    for name in ('passed', 'sourceArchived', 'artifactsArchived', 'resumeVerified',
                 'unchangedBusinessEvidenceReused'):
        need(facts[name] is True, '總驗收、封存或恢復接收未完成')
    entries = facts['entries']
    need(isinstance(entries, dict) and set(entries) == set(ORIGINS), '四入口證據不全')
    expected = (
        ('full-artifact', True, 'artifactVerified routesVerified apiHealthy'),
        ('deployment-alias', False, 'platformVerified sameDeployment'),
        ('redirect-and-api', True, 'redirectVerified directApiHealthy noRedirectFollow'),
        ('inherited-redirect', False, 'configurationUnchanged inheritedEvidenceVerified'),
    )
    for origin, (mode, tested, fields) in zip(ORIGINS, expected):
        entry = entries[origin]
        exact(entry, 'passed reportSha256 mode testedThisRun ' + fields)
        need(entry['passed'] is True and sha(entry['reportSha256']) and
             entry['mode'] == mode and entry['testedThisRun'] is tested,
             '入口證據模式不符；平台指向與沿用不能冒稱HTTP實測')
        need(all(entry[name] is True for name in fields.split()), '入口必要驗收尚未通過')

