import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, writeFile, readFile, symlink, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createManifest, manifestPath } from './build_manifest.mjs';
test('manifest binds actual bytes and source, excludes only itself, rejects symlinks', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'kinu-manifest-'));
  try {
    await writeFile(join(dir, 'index.html'), '<html>tested</html>');
    const first = await createManifest(dir, 'a'.repeat(40));
    const original = await readFile(join(dir, manifestPath), 'utf8');
    assert.equal(first.files['index.html'].bytes, 19);
    await createManifest(dir, 'a'.repeat(40));
    assert.equal(await readFile(join(dir, manifestPath), 'utf8'), original);
    await writeFile(join(dir, 'index.html'), 'changed');
    const next = await createManifest(dir, 'b'.repeat(40));
    assert.notEqual(first.files['index.html'].sha256, next.files['index.html'].sha256);
    await symlink('/etc/hosts', join(dir, 'untrusted'));
    await assert.rejects(createManifest(dir, 'a'.repeat(40)), /Symlink/);
    await assert.rejects(createManifest(dir, 'bad'), /source/);
  } finally { await rm(dir, { recursive: true }); }
});
