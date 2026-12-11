import { render } from '@testing-library/react';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import type { ReactElement } from 'react';
import type { CardBans, UpcomingBans } from '@/api/types';
import { createI18n } from '@/i18n';
import { SRC_DIR, declsFor, readCss, rules } from '@/test/css';
import { BanStamp } from './BanStamp';

// Owner request 2026-12-10: the card images carry a BANNED stamp like the old Scrapheap image:
// a strong red shade from the bottom and a red rounded stamp; an upcoming ban is orange.

async function renderStamp(ui: ReactElement) {
  const i18n = await createI18n();
  const { I18nextProvider } = await import('react-i18next');
  return render(<I18nextProvider i18n={i18n}>{ui}</I18nextProvider>);
}

const NONE: CardBans = { '1v1': false, '2v2': false };
const stampOf = (container: HTMLElement) => container.querySelector('[data-ban-stamp]');
const srText = (container: HTMLElement) =>
  stampOf(container)?.querySelector('.sr-only')?.textContent;
const visible = (container: HTMLElement) =>
  stampOf(container)?.querySelector('[aria-hidden="true"]') as HTMLElement | null;
const slot = (container: HTMLElement, name: string) =>
  stampOf(container)?.querySelector(`[data-slot="${name}"]`)?.textContent;

describe('BanStamp', () => {
  it.each<[string, CardBans | undefined, UpcomingBans | undefined]>([
    ['no data', undefined, undefined],
    ['no ban', NONE, {}],
    ['null upcoming', NONE, undefined],
  ])('renders nothing with %s', async (_label, bans, upcoming) => {
    const { container } = await renderStamp(<BanStamp bans={bans} upcoming={upcoming} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('a ban in effect in both modes: red stamp, BANNED and both modes', async () => {
    const { container } = await renderStamp(
      <BanStamp bans={{ '1v1': true, '2v2': true }} upcoming={{}} />,
    );
    expect(stampOf(container)).toHaveAttribute('data-tone', 'banned');
    expect(slot(container, 'title')).toBe('Banned');
    expect(slot(container, 'short')).toBe('Banned');
    expect(slot(container, 'modes')).toBe('1v1 · 2v2');
    expect(srText(container)).toBe('Banned in 1v1 and 2v2');
    expect(visible(container)?.querySelector('svg')).not.toBeNull();
  });

  it('a ban in effect in one mode names that mode only', async () => {
    const { container } = await renderStamp(<BanStamp bans={{ '1v1': false, '2v2': true }} />);
    expect(stampOf(container)).toHaveAttribute('data-tone', 'banned');
    expect(slot(container, 'modes')).toBe('2v2');
    expect(srText(container)).toBe('Banned in 2v2');
  });

  it('an upcoming ban: orange stamp, BANNED FROM <day month> and the mode', async () => {
    const { container } = await renderStamp(
      <BanStamp bans={NONE} upcoming={{ '2v2': '2026-11-23' }} />,
    );
    expect(stampOf(container)).toHaveAttribute('data-tone', 'upcoming');
    expect(slot(container, 'title')).toBe('Banned from 23 Nov');
    expect(slot(container, 'short')).toBe('From 23 Nov');
    expect(slot(container, 'modes')).toBe('2v2');
    expect(srText(container)).toBe('Banned in 2v2 from 23 Nov 2026');
  });

  it('upcoming in both modes on the same date names both', async () => {
    const { container } = await renderStamp(
      <BanStamp bans={NONE} upcoming={{ '1v1': '2026-11-23', '2v2': '2026-11-23' }} />,
    );
    expect(slot(container, 'modes')).toBe('1v1 · 2v2');
    expect(srText(container)).toBe('Banned in 1v1 and 2v2 from 23 Nov 2026');
  });

  it('upcoming on two dates shows the first one and reads both', async () => {
    const { container } = await renderStamp(
      <BanStamp bans={NONE} upcoming={{ '1v1': '2027-01-05', '2v2': '2026-11-23' }} />,
    );
    expect(slot(container, 'title')).toBe('Banned from 23 Nov');
    expect(slot(container, 'modes')).toBe('2v2');
    expect(srText(container)).toBe('Banned in 2v2 from 23 Nov 2026. Banned in 1v1 from 5 Jan 2027');
  });

  it('in effect in one mode and upcoming in the other: red stamp, the upcoming mode only read', async () => {
    const { container } = await renderStamp(
      <BanStamp bans={{ '1v1': true, '2v2': false }} upcoming={{ '2v2': '2026-11-23' }} />,
    );
    expect(stampOf(container)).toHaveAttribute('data-tone', 'banned');
    expect(slot(container, 'title')).toBe('Banned');
    expect(slot(container, 'modes')).toBe('1v1');
    expect(srText(container)).toBe('Banned in 1v1. Banned in 2v2 from 23 Nov 2026');
  });

  it('hides the drawing from assistive technology and keeps one visually hidden text', async () => {
    const { container } = await renderStamp(<BanStamp bans={{ '1v1': true, '2v2': false }} />);
    const stamp = stampOf(container)!;
    const hidden = stamp.querySelectorAll('[aria-hidden="true"]');
    expect(hidden.length).toBeGreaterThan(0);
    const exposed = [...stamp.children].filter(
      (child) => child.getAttribute('aria-hidden') !== 'true',
    );
    expect(exposed).toHaveLength(1);
    expect(exposed[0]).toHaveClass('sr-only');
  });

  it('announce="upcoming" reads only the upcoming bans (the page already names the others)', async () => {
    const { container, rerender } = await renderStamp(
      <BanStamp
        bans={{ '1v1': true, '2v2': false }}
        upcoming={{ '2v2': '2026-11-23' }}
        announce="upcoming"
      />,
    );
    expect(stampOf(container)).toHaveAttribute('data-tone', 'banned');
    expect(srText(container)).toBe('Banned in 2v2 from 23 Nov 2026');
    rerender(<BanStamp bans={{ '1v1': true, '2v2': false }} upcoming={{}} announce="upcoming" />);
    expect(stampOf(container)).toHaveAttribute('data-tone', 'banned');
    expect(srText(container)).toBeUndefined();
  });

  it('announce="none" draws the stamp without any text for assistive technology', async () => {
    const { container } = await renderStamp(
      <BanStamp bans={{ '1v1': true, '2v2': true }} upcoming={{}} announce="none" />,
    );
    expect(stampOf(container)).toHaveAttribute('data-tone', 'banned');
    expect(srText(container)).toBeUndefined();
  });

  it('has no axe violations', async () => {
    const { container } = await renderStamp(
      <div style={{ position: 'relative', width: 320, height: 447 }}>
        <BanStamp bans={{ '1v1': true, '2v2': false }} upcoming={{ '2v2': '2026-11-23' }} />
      </div>,
    );
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe('BanStamp CSS', () => {
  const css = readCss(join(SRC_DIR, 'components/card/BanStamp.module.css'));

  it('is in the components layer', () => {
    expect(rules(css).every((rule) => rule.atRules[0] === 'layer components')).toBe(true);
  });

  it('covers the card box and never takes a click', () => {
    const root = declsFor(css, '.root');
    expect(root).toContainEqual({ prop: 'position', value: 'absolute' });
    expect(root).toContainEqual({ prop: 'inset', value: '0' });
    expect(root).toContainEqual({ prop: 'pointer-events', value: 'none' });
  });

  it('scales with the card box (container units) and shortens on small cards', () => {
    const sizes = rules(css)
      .flatMap((rule) => rule.decls)
      .filter((d) => d.prop === 'font-size');
    expect(sizes.length).toBeGreaterThan(0);
    expect(sizes.every((d) => d.value.includes('cqw'))).toBe(true);
    expect(rules(css).some((rule) => rule.atRules.some((at) => at.startsWith('container')))).toBe(
      true,
    );
  });

  it('red for a ban in effect, orange for an upcoming one, from the tokens', () => {
    const banned = declsFor(css, ".root[data-tone='banned']")
      .map((d) => d.value)
      .join(' ');
    const upcoming = declsFor(css, ".root[data-tone='upcoming']")
      .map((d) => d.value)
      .join(' ');
    expect(banned).toContain('var(--red');
    expect(upcoming).toContain('var(--orange');
  });
});
