/** F12-h S1.4 and S2.4: `npm run check:dist` checks the font licences and, with
    `VITE_LEGAL_FINAL=1`, the legal contact placeholder. Runs the real script on temporary folders. */
import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { LEGAL_CONTACT } from '@/legal/legalConfig';

const SCRIPT = join(process.cwd(), 'scripts', 'check-dist.mjs');
const PUBLIC_LICENSES = join(process.cwd(), 'public', 'licenses');
const PLACEHOLDER = '[contact e-mail to be set by the owner]';
const folders: string[] = [];

function dist({ licences = true, js = 'console.log(1);' } = {}): string {
  const dir = mkdtempSync(join(tmpdir(), 'check-dist-'));
  folders.push(dir);
  writeFileSync(join(dir, 'index.html'), '<!doctype html><title>Rift Manager</title>');
  mkdirSync(join(dir, 'assets'));
  writeFileSync(join(dir, 'assets', 'index.js'), js);
  if (licences) {
    mkdirSync(join(dir, 'licenses'));
    for (const name of ['OFL-Manrope.txt', 'OFL-SpaceGrotesk.txt'])
      copyFileSync(join(PUBLIC_LICENSES, name), join(dir, 'licenses', name));
  }
  return dir;
}

function run(dir: string, env: Record<string, string> = {}) {
  const { VITE_LEGAL_FINAL: _ignored, ...rest } = process.env;
  void _ignored;
  const result = spawnSync(process.execPath, [SCRIPT, dir], {
    env: { ...rest, ...env },
    encoding: 'utf8',
  });
  return { status: result.status, lines: result.stderr.split('\n').map((line) => line.trim()) };
}

afterEach(() => {
  for (const dir of folders.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe('check-dist: font licences (S1.4)', () => {
  it('fails when the font licences are missing from the build', () => {
    const { status, lines } = run(dist({ licences: false }));
    expect(status).toBe(1);
    expect(lines).toContain(
      '- licenses/OFL-Manrope.txt is missing (the font licence must ship with the build)',
    );
    expect(lines).toContain(
      '- licenses/OFL-SpaceGrotesk.txt is missing (the font licence must ship with the build)',
    );
  });

  it('fails when a licence file is not the OFL text', () => {
    const dir = dist();
    writeFileSync(join(dir, 'licenses', 'OFL-Manrope.txt'), 'MIT License');
    const { lines } = run(dir);
    expect(lines).toContain('- licenses/OFL-Manrope.txt is not the SIL Open Font License 1.1 text');
  });

  it('says nothing about licences when both files ship', () => {
    const { lines } = run(dist());
    expect(lines.filter((line) => line.includes('licenses/'))).toEqual([]);
  });
});

describe('check-dist: VITE_LEGAL_FINAL (S2.4)', () => {
  it('uses the same placeholder as the legal pages', () => {
    expect(LEGAL_CONTACT).toBe(PLACEHOLDER);
  });

  it('fails on the placeholder only with VITE_LEGAL_FINAL=1', () => {
    const dir = dist({ js: `const contact = "${PLACEHOLDER}";` });
    const message =
      '- assets/index.js: still contains the legal contact placeholder (VITE_LEGAL_FINAL=1)';
    expect(run(dir, { VITE_LEGAL_FINAL: '1' }).lines).toContain(message);
    expect(run(dir).lines.filter((line) => line.includes('placeholder'))).toEqual([]);
    expect(run(dir, { VITE_LEGAL_FINAL: '0' }).lines).not.toContain(message);
  });

  it('passes the final check once the contact is set', () => {
    const dir = dist({ js: 'const contact = "privacy@example.test";' });
    const { lines } = run(dir, { VITE_LEGAL_FINAL: '1' });
    expect(lines.filter((line) => line.includes('placeholder'))).toEqual([]);
  });
});
