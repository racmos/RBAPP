import { join } from 'node:path';
import { useState } from 'react';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { SRC_DIR, declsFor, readCss, rules } from '@/test/css';
import { createI18n } from '@/i18n';
import { Modal } from './Modal';
import styles from './Modal.module.css';

async function renderModal(
  props: Omit<React.ComponentProps<typeof Modal>, 'open' | 'onClose' | 'title' | 'children'>,
) {
  const i18n = await createI18n();
  const { I18nextProvider } = await import('react-i18next');
  return render(
    <I18nextProvider i18n={i18n}>
      <Modal open title="Test modal" onClose={() => {}} {...props}>
        Content
      </Modal>
    </I18nextProvider>,
  );
}

describe('Modal (F2-f S10)', () => {
  it('uses the md width by default', async () => {
    await renderModal({});
    const dialog = document.querySelector('dialog');
    expect(dialog).toHaveClass(styles.modal);
    expect(dialog).not.toHaveClass(styles.lg);
    expect(dialog).not.toHaveClass(styles.xl);
  });

  it('adds the lg class when size is lg', async () => {
    await renderModal({ size: 'lg' });
    expect(document.querySelector('dialog')).toHaveClass(styles.lg);
  });

  it('adds the xl class when size is xl', async () => {
    await renderModal({ size: 'xl' });
    expect(document.querySelector('dialog')).toHaveClass(styles.xl);
  });

  it('size full fills the window but a margin, its body taking the free height (S11)', async () => {
    await renderModal({ size: 'full' });
    expect(document.querySelector('dialog')).toHaveClass(styles.full);
    const css = readCss(join(SRC_DIR, 'components/ui/Modal.module.css'));
    expect(declsFor(css, '.full')).toEqual(
      expect.arrayContaining([
        { prop: 'width', value: 'calc(100vw - 2 * var(--pad))' },
        { prop: 'height', value: 'calc(100dvh - 2 * var(--pad))' },
      ]),
    );
    expect(declsFor(css, '.full .surface')).toContainEqual({ prop: 'height', value: '100%' });
    expect(declsFor(css, '.full .body')).toEqual(
      expect.arrayContaining([
        { prop: 'flex', value: '1' },
        { prop: 'min-height', value: '0' },
      ]),
    );
  });

  it('is full screen below 680 px by default and below 860 px with fullScreenBelow md', async () => {
    const { unmount } = await renderModal({ size: 'xl' });
    expect(document.querySelector('dialog')).not.toHaveClass(styles.fullMd);
    unmount();
    await renderModal({ size: 'xl', fullScreenBelow: 'md' });
    expect(document.querySelector('dialog')).toHaveClass(styles.xl, styles.fullMd);
    const css = readCss(join(SRC_DIR, 'components/ui/Modal.module.css'));
    const full = rules(css).filter((rule) => rule.selectors.includes('.fullMd'));
    expect(full.map((rule) => rule.atRules)).toEqual([
      ['layer components', 'media (max-width: 859.98px)'],
    ]);
    expect(full[0]!.decls).toEqual(
      expect.arrayContaining([
        { prop: 'width', value: '100%' },
        { prop: 'height', value: '100%' },
        { prop: 'margin', value: '0' },
      ]),
    );
  });

  it('keeps a small modal as a centred box on a phone; only the big ones take the screen (feedback 2026-12-11)', () => {
    const css = readCss(join(SRC_DIR, 'components/ui/Modal.module.css'));
    const phone = rules(css).filter((rule) => rule.atRules.includes('media (max-width: 679.98px)'));
    const selectors = phone.flatMap((rule) => rule.selectors);
    // the small `.modal` is not stretched to the whole screen and glued to the top ...
    expect(selectors).not.toContain('.modal');
    expect(selectors).not.toContain('.modal .surface');
    // ... while the wide ones still fill it
    expect(selectors).toEqual(expect.arrayContaining(['.lg', '.xl', '.full']));
    // the base rule keeps it centred with a margin around it
    expect(declsFor(css, '.modal')).toEqual(
      expect.arrayContaining([
        { prop: 'width', value: 'min(560px, calc(100vw - 2 * var(--pad)))' },
        { prop: 'margin', value: 'auto' },
      ]),
    );
  });

  it('keeps a tall lg or xl modal inside the phone screen so its body scrolls (deck to collection, 2026-12-24)', () => {
    const css = readCss(join(SRC_DIR, 'components/ui/Modal.module.css'));
    const phone = rules(css).filter((rule) => rule.atRules.includes('media (max-width: 679.98px)'));
    for (const selector of ['.lg .surface', '.xl .surface']) {
      const maxHeights = phone
        .filter((rule) => rule.selectors.includes(selector))
        .flatMap((rule) => rule.decls.filter((decl) => decl.prop === 'max-height'));
      // never unbounded: a surface taller than the screen would push its buttons out of reach
      expect(maxHeights.length, selector).toBeGreaterThan(0);
      expect(maxHeights.at(-1)!.value, selector).toBe('100dvh');
    }
  });

  it('still renders the title and content', async () => {
    await renderModal({ size: 'xl' });
    expect(screen.getByRole('heading', { name: 'Test modal' })).toBeVisible();
    expect(screen.getByText('Content')).toBeVisible();
  });
});

/** A sheet with a button that opens a second modal over it (a card zoom in the card browser). */
function Nested() {
  const [outer, setOuter] = useState(true);
  const [inner, setInner] = useState(false);
  return (
    <>
      <p>{outer ? 'outer open' : 'outer closed'}</p>
      <Modal open={outer} title="Outer" onClose={() => setOuter(false)}>
        <button type="button" onClick={() => setInner(true)}>
          Open inner
        </button>
        <Modal open={inner} title="Inner" onClose={() => setInner(false)}>
          Inner content
        </Modal>
      </Modal>
    </>
  );
}

describe('Modal over a modal', () => {
  async function renderNested() {
    const i18n = await createI18n();
    const { I18nextProvider } = await import('react-i18next');
    render(
      <I18nextProvider i18n={i18n}>
        <Nested />
      </I18nextProvider>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Open inner' }));
    return screen.getByRole('dialog', { name: 'Inner' });
  }

  it('Escape closes only the top one, and focus goes back to its opener', async () => {
    const inner = await renderNested();
    await userEvent.keyboard('{Escape}');
    expect(inner).not.toHaveAttribute('open');
    expect(screen.getByRole('dialog', { name: 'Outer' })).toHaveAttribute('open');
    expect(screen.getByText('outer open')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open inner' })).toHaveFocus();
  });

  it('its close button closes only the top one', async () => {
    const inner = await renderNested();
    await userEvent.click(within(inner).getByRole('button', { name: 'Close' }));
    expect(inner).not.toHaveAttribute('open');
    expect(screen.getByText('outer open')).toBeInTheDocument();
  });
});

describe('Modal surface (owner feedback S24 o)', () => {
  const css = readCss(join(SRC_DIR, 'components/ui/Modal.module.css'));
  const last = (selector: string, prop: string) =>
    declsFor(css, selector).findLast((decl) => decl.prop === prop)?.value;

  it('is opaque: the page behind a sheet or a dialog never shows through', () => {
    // the panel tone over an opaque base, like the combobox popup
    expect(last('.surface', 'background-color')).toBe('var(--bg-0)');
    expect(last('.surface', 'background-image')).toBe(
      'linear-gradient(var(--panel-3), var(--panel-3))',
    );
    expect(declsFor(css, '.surface').some((decl) => decl.prop === 'background')).toBe(false);
  });

  it('keeps the backdrop dim and translucent', () => {
    expect(last('.dialog::backdrop', 'background')).toBe('rgba(3, 14, 19, 0.72)');
  });
});

describe('Modal that cannot be dismissed (F9-j S6)', () => {
  function Locked({ onClose }: { onClose: () => void }) {
    return (
      <Modal open title="Locked" onClose={onClose} dismissible={false}>
        <button type="button">Inside</button>
      </Modal>
    );
  }

  it('ignores Escape, the backdrop and the cancel event, and has no close button', async () => {
    const i18n = await createI18n();
    const { I18nextProvider } = await import('react-i18next');
    let closed = 0;
    render(
      <I18nextProvider i18n={i18n}>
        <Locked onClose={() => (closed += 1)} />
      </I18nextProvider>,
    );
    const dialog = screen.getByRole('dialog', { name: 'Locked' });
    expect(within(dialog).queryByRole('button', { name: 'Close' })).toBeNull();
    await userEvent.keyboard('{Escape}');
    await userEvent.pointer({ keys: '[MouseLeft]', target: dialog });
    const cancel = new Event('cancel', { cancelable: true });
    dialog.dispatchEvent(cancel);
    expect(cancel.defaultPrevented).toBe(true);
    expect(dialog).toHaveAttribute('open');
    expect(closed).toBe(0);
  });
});
