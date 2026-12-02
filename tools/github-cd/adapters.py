"""Fixed-host adapters for the installed publisher. Credentials never reach logs.

No deployment creation, IAM, secrets APIs, arbitrary command or rollback action.
Only the explicit promote method writes to Vercel. No HTTP write retries.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from core import PROJECT, TEAM, DOMAINS, ORIGINS, NAMESPACE, Stop, need, canonical, digest, atomic, decode, validate_files
import github_ci


ARCHIVE_REPO = 'jessicaKY/kinu-tabi-release-archive'
ARCHIVE_ID = 1480153974
ARCHIVE_ANCHOR = '4e993f33d5753197881ac7590b54f534df370014'


def archive_description(candidate):
    return 'Verified KINU TABI frontend ' + candidate['sourceCommit'] + '\nManifest SHA-256 ' + digest(candidate)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Stop('Unexpected HTTP redirect refused')


class InspectRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, headers=None, method='GET', limit=16 * 1024 * 1024, data=None):
    # No ambient proxy or redirect can receive an API credential.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                        urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        req = urllib.request.Request(url, headers=headers or {}, method=method, data=data)
        with opener.open(req, timeout=30) as response:
            data = response.read(limit + 1)
        need(len(data) <= limit, 'Response exceeds bound')
        return data
    except (urllib.error.URLError, TimeoutError) as exc:
        # Do not include signed URLs, request headers, or response bodies in errors.
        raise Stop('HTTP request failed; inspect platform state before retrying writes') from None


class Adapters:
    def __init__(self, credentials, policy, allowed_signers, state_dir):
        self.credentials = Path(credentials)
        self.policy = policy
        self.allowed_signers = Path(allowed_signers)
        self.state_dir = Path(state_dir)

    def token(self, name):
        path = self.credentials / name
        st = path.lstat()
        import os, stat
        need(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_mode & 0o077 == 0,
             'Credential file must be publisher-owned mode 0600')
        value = path.read_text().strip()
        need(10 <= len(value) <= 4096 and not any(c.isspace() for c in value), 'Invalid credential format')
        return value

    def github(self, endpoint):
        prefix = 'repos/' + github_ci.REPO + '/'
        tail = endpoint[len(prefix):] if endpoint.startswith(prefix) else ''
        need(any(re.fullmatch(p, tail) for p in (
            r'actions/runs/[1-9][0-9]*', r'actions/runs/[1-9][0-9]*/attempts/[1-9][0-9]*/jobs\?per_page=100',
            r'actions/runs/[1-9][0-9]*/artifacts\?per_page=100',
            r'git/commits/[0-9a-f]{40}', r'git/trees/[0-9a-f]{40}\?recursive=1', r'git/ref/heads/main',
            r'compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}')),
             'GitHub endpoint outside fixed read allowlist')
        return json.loads(request('https://api.github.com/' + endpoint,
                          {'Authorization': 'Bearer ' + self.token('github-token'),
                           'Accept': 'application/vnd.github+json', 'User-Agent': 'kinu-controlled-publisher'}))

    def vercel(self, path, method='GET'):
        patterns = [r'/v13/deployments/dpl_[A-Za-z0-9]{10,80}', '/v9/projects/' + PROJECT,
                    r'/v4/aliases/(?:www\.jessicakylin\.com|kinu-tabi\.vercel\.app)']
        if method == 'POST':
            patterns = [r'/v10/projects/' + PROJECT + r'/promote/dpl_[A-Za-z0-9]{10,80}']
        need(method in ('GET', 'POST') and any(re.fullmatch(p, path) for p in patterns), 'Vercel endpoint outside allowlist')
        raw = request('https://api.vercel.com' + path + '?teamId=' + TEAM,
                      {'Authorization': 'Bearer ' + self.token('vercel-token')}, method)
        return json.loads(raw) if raw else {}

    def stage_source(self, source, ci_run, ci_attempt, previous, previous_deployment):
        ci = github_ci.collect(self.policy, source, ci_run, ci_attempt, api=self.github,
                               required_services=('frontend',))
        # Product updates cannot replace the code that will later receive secrets.
        trusted = os.environ.get('GITHUB_SHA', '')
        need(re.fullmatch('[0-9a-f]{40}', trusted) is not None, '缺少目前受審查的發布程式版本')
        trusted_tree = self.github('repos/' + github_ci.REPO + '/git/commits/' + trusted)['tree']['sha']
        def controls(tree_sha):
            tree = self.github('repos/' + github_ci.REPO + '/git/trees/' + tree_sha + '?recursive=1')
            need(tree.get('truncated') is False and tree.get('sha') == tree_sha, '發布程式清單不完整')
            return {e['path']: (e['mode'], e['type'], e['sha']) for e in tree['tree']
                    if e['path'].startswith(('tools/github-cd/', 'tools/github-services/')) and e['type'] != 'tree'}
        need(controls(ci['treeSha']) == controls(trusted_tree), '發布程式有改動，須另行審查，不能當一般產品更新')
        current = self.github('repos/' + github_ci.REPO + '/git/ref/heads/main')['object']['sha']
        need(current in (previous, source), 'main已變，先處理目前候選')
        comparison = self.github('repos/' + github_ci.REPO + '/compare/' + previous + '...' + source)
        need(comparison.get('status') in ('ahead', 'identical') and comparison.get('behind_by') == 0, '只接受快轉的新版本')
        project = self.vercel('/v9/projects/' + PROJECT)
        need(project.get('id') == PROJECT and project.get('accountId') == TEAM and
             project.get('autoAssignCustomDomains') is False, '自動上線必須關閉')
        need(all(self.vercel('/v4/aliases/' + d).get('deploymentId') == previous_deployment for d in DOMAINS),
             '正式別名已變')
        return current

    def inspect_cancelled_source(self, active):
        current = self.github('repos/' + github_ci.REPO + '/git/ref/heads/main')['object']['sha']
        need(current in (active['baseMain'], active['sourceCommit']), 'main有第三個版本，停止取消')
        project = self.vercel('/v9/projects/' + PROJECT)
        need(project.get('autoAssignCustomDomains') is False and all(
            self.vercel('/v4/aliases/' + d).get('deploymentId') == active['previousDeployment'] for d in DOMAINS),
            '正式站已變，不能取消')
        return current

    def advance_main(self, source):
        # Fixed target and fast-forward only; intent is persisted by the caller first.
        return json.loads(request('https://api.github.com/repos/' + github_ci.REPO + '/git/refs/heads/main',
            {'Authorization': 'Bearer ' + self.token('github-token'), 'Content-Type': 'application/json',
             'Accept': 'application/vnd.github+json'}, method='PATCH', data=canonical({'sha': source, 'force': False})))

    def discover_files(self, origin, source):
        path = 'assets/kinu-release-manifest.json'
        raw = self.asset(origin, path, 2 * 1024 * 1024, staged=True)
        value = decode(raw)
        need(type(value) is dict and set(value) == {'version', 'sourceCommit', 'files'} and
             value['version'] == 1 and value['sourceCommit'] == source, '成品清單與版本不符')
        files = value['files']
        validate_files(files)
        need(path not in files and all(not n.startswith('api/') and not any(p.startswith('.') for p in n.split('/')) for n in files),
             '成品清單包含未允許路徑')
        need(sum(x['bytes'] for x in files.values()) <= 180 * 1024 * 1024, '本次成品超過已預留封存額度')
        files[path] = {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
        return files

    def observe(self, candidate):
        ci = github_ci.collect(self.policy, candidate['sourceCommit'], candidate['ciRun'],
                               candidate['ciAttempt'], api=self.github, required_services=('frontend',))
        ref = self.github('repos/' + github_ci.REPO + '/git/ref/heads/main')
        project = self.vercel('/v9/projects/' + PROJECT)
        deployment = self.vercel('/v13/deployments/' + candidate['deployment'])
        aliases = {domain: self.vercel('/v4/aliases/' + domain) for domain in DOMAINS}
        need(project.get('id') == PROJECT and project.get('accountId') == TEAM, 'Wrong Vercel project/team')
        need(all(a.get('projectId') == PROJECT for a in aliases.values()), 'Alias belongs to another project')
        project_id = deployment.get('projectId') or (deployment.get('project') or {}).get('id')
        need(project_id == PROJECT, 'Deployment belongs to another project')
        hostname = deployment.get('url')
        need(type(hostname) is str and re.fullmatch(r'kinu-tabi-[a-zA-Z0-9-]+\.vercel\.app', hostname), 'Unexpected deployment hostname')
        meta = deployment.get('meta') or {}
        need(type(deployment.get('projectSettings')) is dict, 'Deployment build settings unavailable')
        # Fingerprint only non-secret build/routing metadata. It is not an env-value attestation.
        config = {k: deployment.get(k) for k in ('id', 'url', 'target', 'projectSettings', 'routes', 'regions')}
        config['sha'] = meta.get('githubCommitSha')
        config['currentProjectSettings'] = {k: project.get(k) for k in
            ('framework', 'rootDirectory', 'nodeVersion', 'buildCommand', 'installCommand', 'outputDirectory')}
        return {'project': PROJECT, 'team': TEAM,
                'autoAssignCustomDomains': project.get('autoAssignCustomDomains'),
                'aliases': {d: aliases[d].get('deploymentId') for d in DOMAINS},
                'candidateReady': deployment.get('readyState') == 'READY',
                'candidateTarget': deployment.get('target'), 'candidateSha': meta.get('githubCommitSha'),
                'candidateBranch': meta.get('githubCommitRef'), 'candidateDeployment': deployment.get('id'),
                'mainSha': (ref.get('object') or {}).get('sha'), 'ciPassed': ci['passed'],
                'fingerprint': digest(config), 'origin': 'https://' + hostname}

    def asset(self, origin, path, size, staged=False):
        need(origin in ORIGINS or re.fullmatch(r'https://kinu-tabi-[A-Za-z0-9-]+\.vercel\.app', origin), 'Unapproved origin')
        url = origin + '/' + urllib.parse.quote(path, safe='/@+-._')
        headers = {}
        if staged:
            # Deployment protection access, not a deployment permission.
            headers['x-vercel-protection-bypass'] = self.token('vercel-bypass')
        if origin == 'https://43.213.13.28' and not path.startswith('api/'):
            # Verify exactly one expected 307, preserving path, without disabling TLS.
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), InspectRedirect())
            try:
                with opener.open(url, timeout=30):
                    raise Stop('Expected canonical redirect')
            except urllib.error.HTTPError as exc:
                need(exc.code == 307 and exc.headers.get('Location') == 'https://' + DOMAINS[0] + '/' + urllib.parse.quote(path, safe='/@+-._'),
                     'Redirect target/status mismatch')
            url = 'https://' + DOMAINS[0] + '/' + urllib.parse.quote(path, safe='/@+-._')
        return request(url, headers, limit=size)

    def check_assets(self, origin, candidate, archive):
        staged = origin not in ORIGINS
        def check(path, meta):
            data = self.asset(origin, path, meta['bytes'], staged=staged)
            need(len(data) == meta['bytes'] and hashlib.sha256(data).hexdigest() == meta['sha256'], 'Served file mismatch: ' + path)
            if archive is not None:
                dest = Path(archive) / 'files' / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open('xb') as f:
                    f.write(data); f.flush()
                    import os
                    os.fsync(f.fileno())
            return path
        errors = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(check, path, meta) for path, meta in candidate['files'].items()]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    errors.append(type(exc).__name__)
        need(not errors, 'One or more served files failed verification')

    def promote(self, deployment_id):
        return self.vercel('/v10/projects/' + PROJECT + '/promote/' + deployment_id, method='POST')

    def keep_manual_publication(self):
        # Vercel promotion can restore auto-assignment. Restore only the approved
        # false value, never retry a promotion and never change another setting.
        project = self.vercel('/v9/projects/' + PROJECT)
        need(project.get('id') == PROJECT and project.get('accountId') == TEAM, 'Wrong Vercel project/team')
        if project.get('autoAssignCustomDomains') is True:
            request('https://api.vercel.com/v9/projects/' + PROJECT + '?teamId=' + TEAM,
                    {'Authorization': 'Bearer ' + self.token('vercel-token'), 'Content-Type': 'application/json'},
                    method='PATCH', data=b'{"autoAssignCustomDomains":false}')
            project = self.vercel('/v9/projects/' + PROJECT)
        need(project.get('autoAssignCustomDomains') is False, '自動上線尚未關閉，保留發布鎖')

    def archive_location(self, unused_output):
        # Large binaries never enter cd-output, including a failed upload run.
        directory = self.state_dir / 'release-payload'
        directory.mkdir(mode=0o700)
        return directory

    def verify_archive_repository(self):
        metadata = decode(request('https://api.github.com/repos/' + ARCHIVE_REPO,
                                  {'Authorization': 'Bearer ' + self.token('archive-token'),
                                   'Accept': 'application/vnd.github+json'}))
        need(metadata.get('private') is True and metadata.get('id') == ARCHIVE_ID and
             metadata.get('full_name') == ARCHIVE_REPO, 'Archive repository privacy or identity changed')

    def release_api(self, tail, body=None, binary=None):
        prefix = 'repos/' + ARCHIVE_REPO + '/'
        read = re.fullmatch(r'releases/(?:tags/cd-frontend-[1-9][0-9]*-1|assets/[1-9][0-9]*|[1-9][0-9]*/assets\?per_page=100)', tail)
        create = tail == 'releases' and body is not None and binary is None
        upload = re.fullmatch(r'releases/[1-9][0-9]*/assets\?name=frontend-[0-9a-f]{64}\.zip', tail) and binary is not None and body is None
        need((read and body is None and binary is None) or create or upload, 'Release API outside archive scope')
        headers = {'Authorization': 'Bearer ' + self.token('archive-token'),
                   'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'}
        data = canonical(body) if body is not None else binary
        if upload: headers['Content-Type'] = 'application/zip'
        return json.loads(request(('https://uploads.github.com/' if upload else 'https://api.github.com/') + prefix + tail,
                                  headers, method='POST' if data is not None else 'GET', data=data))

    def release_bytes(self, asset_id, maximum):
        need(type(asset_id) is int and asset_id > 0 and 0 < maximum <= 200 * 1024**2, 'Invalid release asset')
        url = 'https://api.github.com/repos/' + ARCHIVE_REPO + '/releases/assets/' + str(asset_id)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), InspectRedirect(),
                                            urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        headers = {'Authorization': 'Bearer ' + self.token('archive-token'), 'Accept': 'application/octet-stream'}
        try:
            try:
                response = opener.open(urllib.request.Request(url, headers=headers), timeout=30)
            except urllib.error.HTTPError as error:
                try:
                    need(error.code == 302, 'Archive download failed')
                    location = error.headers.get('Location', '')
                    parsed = urllib.parse.urlsplit(location)
                    need(parsed.scheme == 'https' and parsed.hostname == 'release-assets.githubusercontent.com' and
                         not parsed.username and not parsed.password and parsed.port in (None, 443) and not parsed.fragment,
                         'Unapproved archive redirect')
                finally:
                    error.close()
                # The signed destination receives no repository credential.
                return request(location, limit=maximum)
            with response:
                data = response.read(maximum + 1)
            need(len(data) <= maximum, 'Archive exceeds expected size')
            return data
        except (urllib.error.URLError, TimeoutError):
            raise Stop('Archive download failed; signed URL omitted') from None

    @staticmethod
    def verify_release_zip(raw, candidate):
        import io, zipfile
        need(0 < len(raw) <= 200 * 1024**2, 'Archive size outside reservation')
        with zipfile.ZipFile(io.BytesIO(raw)) as zipped:
            names = zipped.namelist()
            expected = {'manifest.json'} | {'files/' + p for p in candidate['files']}
            need(len(names) == len(set(names)) and set(names) == expected, 'Archive member inventory differs')
            manifest = zipped.getinfo('manifest.json')
            need(manifest.file_size <= 2 * 1024**2 and zipped.read(manifest) == canonical(candidate), 'Archive source manifest differs')
            for path, meta in candidate['files'].items():
                entry = zipped.getinfo('files/' + path)
                need(entry.file_size == meta['bytes'] and not entry.flag_bits & 1 and
                     (entry.external_attr >> 16) & 0o170000 in (0, 0o100000), 'Archive entry type or size differs')
                value = zipped.read(entry)
                need(hashlib.sha256(value).hexdigest() == meta['sha256'], 'Archived file hash differs')
        return True

    def archive_release(self, run, candidate, directory):
        import zipfile
        need(run['attempt'] == 1 and type(run['id']) is int and run['id'] > 0, 'Archive run mismatch')
        # The shared checking lock and deterministic tag are durable before POST.
        tag = 'cd-frontend-' + str(run['id']) + '-1'
        archive = self.state_dir / 'frontend.zip'
        with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
            zipped.writestr('manifest.json', canonical(candidate))
            for path, meta in sorted(candidate['files'].items()):
                source = Path(directory) / 'files' / path
                need(source.is_file() and not source.is_symlink() and source.stat().st_size == meta['bytes'] and
                     hashlib.sha256(source.read_bytes()).hexdigest() == meta['sha256'], 'Local archive source changed')
                zipped.write(source, 'files/' + path)
        raw = archive.read_bytes()
        self.verify_release_zip(raw, candidate)
        digest_value = 'sha256:' + hashlib.sha256(raw).hexdigest()
        name = 'frontend-' + digest_value[7:] + '.zip'
        self.verify_archive_repository()
        created = self.release_api('releases', body={'tag_name': tag, 'target_commitish': ARCHIVE_ANCHOR,
            'name': tag, 'body': archive_description(candidate),
            'draft': False, 'prerelease': True, 'make_latest': 'false'})
        need(type(created.get('id')) is int and created['id'] > 0 and created.get('tag_name') == tag and
             created.get('draft') is False and created.get('target_commitish') == ARCHIVE_ANCHOR and
             created.get('body') == archive_description(candidate), 'Release creation response unclear')
        asset = self.release_api('releases/' + str(created['id']) + '/assets?name=' + name, binary=raw)
        need(asset.get('state') == 'uploaded' and asset.get('name') == name and asset.get('digest') == digest_value and
             asset.get('size') == len(raw) and type(asset.get('id')) is int and asset['id'] > 0, 'Archive upload response unclear')
        # Independent retrieval, with a full ZIP/file verification, is required.
        downloaded = self.release_bytes(asset['id'], len(raw))
        need(hashlib.sha256(downloaded).hexdigest() == digest_value[7:], 'Uploaded archive digest differs')
        self.verify_release_zip(downloaded, candidate)
        return {'backend': 'github-release', 'repository': ARCHIVE_REPO, 'repositoryId': ARCHIVE_ID,
                'releaseId': created['id'], 'tag': tag, 'id': asset['id'],
                'name': name, 'digest': digest_value, 'size_in_bytes': len(raw), 'expires_at': None,
                'sourceCommit': candidate['sourceCommit'], 'manifestSha256': digest(candidate)}

    def archive_ready(self, run, candidate):
        prefix = 'repos/' + github_ci.REPO + '/actions/runs/' + str(run['id'])
        value = self.github(prefix)
        manual = (value.get('event') == 'workflow_dispatch' and
                  value.get('path') == '.github/workflows/frontend-cd.yml' and
                  value.get('head_sha') == candidate['sourceCommit'] and 'event' not in run)
        automatic = False
        if run.get('workflow') == '.github/workflows/frontend-auto-prepare.yml':
            from auto_prepare import validate_ci_run
            need(run.get('event') in ('workflow_run', 'workflow_dispatch') and
                 value.get('event') == run['event'] and value.get('path') == run['workflow'] and
                 github_ci.sha(run.get('controllerCommit')) and value.get('head_sha') == run['controllerCommit'] and
                 value.get('head_branch') == 'main' and run.get('sourceCommit') == candidate['sourceCommit'] and
                 run.get('ciRun') == candidate['ciRun'] and
                 (value.get('actor') or {}).get('id') == 55948621 and
                 (value.get('triggering_actor') or {}).get('id') == 55948621,
                 '自動準備來源或控制版本不符')
            validate_ci_run(self.github('repos/' + github_ci.REPO + '/actions/runs/' + str(run['ciRun'])),
                            candidate['sourceCommit'])
            automatic = True
        need(value.get('status') == 'completed' and value.get('conclusion') == 'success' and
             (manual or automatic) and value.get('run_attempt') == 1 and
             (value.get('repository') or {}).get('full_name') == github_ci.REPO,
             '準備工作尚未成功完成，不能上線')
        tag = 'cd-frontend-' + str(run['id']) + '-1'
        self.verify_archive_repository()
        release = self.release_api('releases/tags/' + tag)
        need(release.get('tag_name') == tag and release.get('draft') is False and
             release.get('target_commitish') == ARCHIVE_ANCHOR and
             release.get('body') == archive_description(candidate), 'Release source differs')
        items = self.release_api('releases/' + str(release['id']) + '/assets?per_page=100')
        need(len(items) == 1, 'Release archive missing or ambiguous')
        item = items[0]
        need(item.get('state') == 'uploaded' and re.fullmatch(r'frontend-[0-9a-f]{64}\.zip', item.get('name', '')) and
             item.get('digest') == 'sha256:' + item['name'][9:-4] and
             0 < item.get('size', 0) <= 200 * 1024**2, 'Release archive metadata differs')
        return {'backend': 'github-release', 'repository': ARCHIVE_REPO, 'repositoryId': ARCHIVE_ID,
                'releaseId': release['id'], 'tag': tag, 'id': item['id'],
                'name': item['name'], 'digest': item['digest'], 'size_in_bytes': item['size'], 'expires_at': None,
                'sourceCommit': candidate['sourceCommit'], 'manifestSha256': digest(candidate)}

    def check_redirect(self):
        # Check a single representative redirect without following or downloading
        # the canonical frontend again. Keep TLS verification and the query string.
        path = '/looks?cd-check=redirect'
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), InspectRedirect(),
                                            urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        try:
            with opener.open('https://43.213.13.28' + path, timeout=30):
                raise Stop('Expected canonical redirect')
        except urllib.error.HTTPError as exc:
            try:
                need(exc.code == 307 and exc.headers.get('Location') == 'https://' + DOMAINS[0] + path,
                     'Redirect target/status mismatch')
            finally:
                exc.close()

    def check_four(self, candidate, aliases):
        # Full artifact verification belongs to the canonical origin only.
        # Aliases were read from authenticated Vercel APIs by CloudPublisher.live;
        # the controller reads them again after these checks before completing.
        canonical_origin, alias_origin, aws_origin = ORIGINS
        routes = sorted(set(['/looks'] + candidate['routes']))
        tasks = [('file', path, meta) for path, meta in candidate['files'].items()]
        tasks += [('route', route.lstrip('/'), candidate['files']['index.html']) for route in routes]
        tasks += [('health', canonical_origin, None), ('health', aws_origin, None), ('redirect', aws_origin, None)]
        failures = []
        alias_ok = aliases == {domain: candidate['deployment'] for domain in DOMAINS}
        if not alias_ok:
            failures.append(('alias', alias_origin))
        def check(kind, path, meta):
            if kind == 'redirect':
                self.check_redirect()
            elif kind == 'health':
                health = json.loads(self.asset(path, 'api/health', 65536))
                body = health.get('data', health)
                need(body.get('schemaVersion') == candidate['schema'] and body.get('database') == 'connected',
                     'API health mismatch')
            else:
                data = self.asset(canonical_origin, path, meta['bytes'])
                need(len(data) == meta['bytes'] and hashlib.sha256(data).hexdigest() == meta['sha256'],
                     'File/route mismatch')
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(check, *task): task[:2] for task in tasks}
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception:
                    failures.append(futures[future])
        return {'verificationVersion': 2, 'sourceCommit': candidate['sourceCommit'], 'passed': not failures,
                'failures': sorted(failures), 'entries': [
                    {'origin': canonical_origin, 'mode': 'full-artifact',
                     'buildFilesMatched': sum(('file', p) not in failures for p in candidate['files']),
                     'routesVerified': [r for r in routes if ('route', r.lstrip('/')) not in failures],
                     'apiHealthy': ('health', canonical_origin) not in failures, 'schema': candidate['schema']},
                    {'origin': alias_origin, 'mode': 'deployment-alias', 'deployment': aliases.get(DOMAINS[1]),
                     'deploymentMatched': alias_ok},
                    {'origin': aws_origin, 'mode': 'redirect-and-api',
                     'redirectVerified': ('redirect', aws_origin) not in failures,
                     'redirectPath': '/looks?cd-check=redirect',
                     'apiHealthy': ('health', aws_origin) not in failures, 'schema': candidate['schema']}]}
