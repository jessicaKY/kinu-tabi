// Runs after the existing Vite build, without rebuilding or reading secrets.
import { readdir, readFile, writeFile, lstat, mkdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve, join, relative, sep } from 'node:path';
import { execFileSync } from 'node:child_process';

export const manifestPath = 'assets/kinu-release-manifest.json';
export async function createManifest(root, sourceCommit) {
  if (!/^[a-f0-9]{40}$/.test(sourceCommit)) throw new Error('Missing exact source commit');
  root = resolve(root);
  const files = {};
  async function visit(dir) {
    for (const name of (await readdir(dir)).sort()) {
      const full = join(dir, name), info = await lstat(full);
      if (info.isSymbolicLink()) throw new Error('Symlink in build output');
      if (info.isDirectory()) { await visit(full); continue; }
      if (!info.isFile()) throw new Error('Non-file in build output');
      const path = relative(root, full).split(sep).join('/');
      if (path === manifestPath) continue;
      if (!/^[A-Za-z0-9_./@+ -]+$/.test(path) || path.split('/').some(x => x.startsWith('.')) || path.startsWith('api/'))
        throw new Error('Unexpected public build path');
      const bytes = await readFile(full);
      files[path] = { bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex') };
    }
  }
  await visit(root);
  if (!files['index.html'] || Object.keys(files).length > 5000 || Object.values(files).reduce((n, f) => n + f.bytes, 0) > 180 * 1024 ** 2)
    throw new Error('Build inventory exceeds approved archive budget');
  const value = { version: 1, sourceCommit, files };
  await mkdir(join(root, 'assets'), { recursive: true });
  await writeFile(join(root, manifestPath), JSON.stringify(value) + '\n');
  return value;
}

if (process.argv[1] && resolve(process.argv[1]) === new URL(import.meta.url).pathname) {
  const supplied = process.env.VERCEL_GIT_COMMIT_SHA || process.env.GITHUB_SHA ||
    execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  const value = await createManifest('dist', supplied);
  console.log(`Release manifest: ${value.sourceCommit}, ${Object.keys(value.files).length} files`);
}
