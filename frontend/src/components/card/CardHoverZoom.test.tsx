// Owner feedback 2026-12-10 S2 / S6: hovering a card image shows it bigger, on a mouse only.
import { fireEvent, render, screen } from '@testing-library/react';
import { join } from 'node:path';
import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';
import { createI18n } from '@/i18n';
import { SRC_DIR, declsFor, readCss, rules } from '@/test/css';
import { champion } from '@/test/fixtures/cards';
import { setHover } from '@/test/viewport';
import { CardHoverZoom, ZOOM_WIDTH, zoomPosition } from './CardHoverZoom';

async function renderZoom(ui: ReactElement) {
  const i18n = await createI18n();
  const { I18nextProvider } = await import('react-i18next');
  return render(<I18nextProvider i18n={i18n}>{ui}</I18nextProvider>);
}

const trigger = (
  <CardHoverZoom card={champion}>
    <span data-testid="thumb">thumb</span>
  </CardHoverZoom>
);

describe('CardHoverZoom', () => {
  it('shows the full card image while a mouse hovers the image', async () => {
    setHover(true);
    await renderZoom(trigger);
    const anchor = screen.getByTestId('thumb').parentElement!;
    expect(screen.queryByTestId('card-zoom')).toBeNull();

    fireEvent.mouseEnter(anchor);
    const zoom = screen.getByTestId('card-zoom');
    // not interactive and not announced: the image is decoration over the page
    expect(zoom).toHaveAttribute('aria-hidden', 'true');
    expect(zoom.querySelector('img')).toHaveAttribute('src', champion.image_src);
    expect(zoom.querySelector('img')).toHaveAttribute('alt', '');
    expect(zoom.style.width).toBe(`${ZOOM_WIDTH}px`);
    // outside the anchor (a portal), so nothing in the layout moves
    expect(anchor).not.toContainElement(zoom);
    expect(anchor.children).toHaveLength(1);

    fireEvent.mouseLeave(anchor);
    expect(screen.queryByTestId('card-zoom')).toBeNull();
  });

  it('inside a modal dialog it goes into the dialog, so it shows above it (S11)', async () => {
    setHover(true);
    await renderZoom(
      <dialog open data-testid="dialog">
        <div>{trigger}</div>
      </dialog>,
    );
    fireEvent.mouseEnter(screen.getByTestId('thumb').parentElement!);
    // a modal dialog is in the top layer: a zoom left in the body would sit under it
    expect(screen.getByTestId('dialog')).toContainElement(screen.getByTestId('card-zoom'));
  });

  it('the zoomed card carries the banned stamp, drawn only (the zoom is not announced)', async () => {
    setHover(true);
    await renderZoom(trigger);
    fireEvent.mouseEnter(screen.getByTestId('thumb').parentElement!);
    const stamp = screen.getByTestId('card-zoom').querySelector('[data-ban-stamp]');
    expect(stamp).toHaveAttribute('data-tone', 'banned');
    expect(stamp?.querySelector('.sr-only')).toBeNull();
  });

  it('never shows on a touch screen (no hover)', async () => {
    setHover(false);
    await renderZoom(trigger);
    fireEvent.mouseEnter(screen.getByTestId('thumb').parentElement!);
    expect(screen.queryByTestId('card-zoom')).toBeNull();
  });

  it('closes when the page scrolls', async () => {
    setHover(true);
    await renderZoom(trigger);
    fireEvent.mouseEnter(screen.getByTestId('thumb').parentElement!);
    expect(screen.getByTestId('card-zoom')).toBeInTheDocument();
    fireEvent.scroll(window);
    expect(screen.queryByTestId('card-zoom')).toBeNull();
  });

  it('a battlefield zooms in a landscape box', async () => {
    setHover(true);
    await renderZoom(
      <CardHoverZoom card={champion} shape="landscape">
        <span data-testid="thumb">thumb</span>
      </CardHoverZoom>,
    );
    fireEvent.mouseEnter(screen.getByTestId('thumb').parentElement!);
    const zoom = screen.getByTestId('card-zoom');
    expect(Number.parseFloat(zoom.style.width)).toBeGreaterThan(
      Number.parseFloat(zoom.style.height),
    );
    expect(zoom.querySelector('[data-shape="landscape"]')).not.toBeNull();
  });

  it('the zoom is fixed over the page and ignores the pointer', () => {
    const css = readCss(join(SRC_DIR, 'components/card/CardHoverZoom.module.css'));
    expect(declsFor(css, '.zoom')).toContainEqual({ prop: 'pointer-events', value: 'none' });
    expect(declsFor(css, '.zoom')).toContainEqual({ prop: 'position', value: 'fixed' });
    expect(rules(css).every((rule) => rule.atRules[0] === 'layer components')).toBe(true);
  });
});

describe('zoomPosition', () => {
  const viewport = { width: 1280, height: 800 };
  const size = { width: 320, height: 447 };

  it('opens to the right of the image, centred on it', () => {
    const rect = { left: 100, right: 200, top: 300, bottom: 440 };
    expect(zoomPosition(rect, viewport, size)).toEqual({ left: 212, top: 146.5 });
  });

  it('opens to the left when the right side has no room', () => {
    const rect = { left: 1100, right: 1200, top: 300, bottom: 440 };
    expect(zoomPosition(rect, viewport, size)).toEqual({ left: 768, top: 146.5 });
  });

  it('stays inside the viewport near the top and the bottom', () => {
    expect(zoomPosition({ left: 100, right: 200, top: 0, bottom: 40 }, viewport, size).top).toBe(8);
    expect(zoomPosition({ left: 100, right: 200, top: 760, bottom: 800 }, viewport, size).top).toBe(
      800 - 8 - 447,
    );
  });

  it('keeps inside a narrow window when neither side has room', () => {
    const narrow = { width: 500, height: 800 };
    const { left } = zoomPosition({ left: 150, right: 350, top: 300, bottom: 440 }, narrow, size);
    expect(left).toBeGreaterThanOrEqual(8);
    expect(left + size.width).toBeLessThanOrEqual(500 - 8);
  });
});
