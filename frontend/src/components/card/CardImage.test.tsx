import { fireEvent, render, screen } from '@testing-library/react';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import type { ReactElement } from 'react';
import { createI18n } from '@/i18n';
import { SRC_DIR, declsFor, readCss } from '@/test/css';
import { champion, noImage } from '@/test/fixtures/cards';
import { CardImage } from './CardImage';

async function renderCardImage(ui: ReactElement) {
  const i18n = await createI18n();
  const { I18nextProvider } = await import('react-i18next');
  return render(<I18nextProvider i18n={i18n}>{ui}</I18nextProvider>);
}

describe('CardImage', () => {
  it('uses thumb source for thumb size when available', async () => {
    await renderCardImage(<CardImage card={champion} size="thumb" />);
    const img = screen.getByRole('img', { name: champion.name }) as HTMLImageElement;
    expect(img.src).toContain(champion.image_thumb_src!);
  });

  it('falls back to full source when thumb is missing', async () => {
    const card = { ...champion, image_thumb_src: null };
    await renderCardImage(<CardImage card={card} size="thumb" />);
    const img = screen.getByRole('img', { name: card.name }) as HTMLImageElement;
    expect(img.src).toContain(card.image_src!);
  });

  it('always uses full source for full size', async () => {
    await renderCardImage(<CardImage card={champion} size="full" />);
    const img = screen.getByRole('img', { name: champion.name }) as HTMLImageElement;
    expect(img.src).toContain(champion.image_src!);
    expect(img.src).not.toContain(champion.image_thumb_src!);
  });

  it('sets width, height, decoding and lazy loading by default', async () => {
    await renderCardImage(<CardImage card={champion} size="tile" />);
    const img = screen.getByRole('img') as HTMLImageElement;
    expect(img).toHaveAttribute('width', '352');
    expect(img).toHaveAttribute('height', '492');
    expect(img).toHaveAttribute('decoding', 'async');
    expect(img).toHaveAttribute('loading', 'lazy');
  });

  it('uses eager loading when priority is set', async () => {
    await renderCardImage(<CardImage card={champion} size="tile" priority />);
    const img = screen.getByRole('img') as HTMLImageElement;
    expect(img).toHaveAttribute('loading', 'eager');
  });

  it('is decorative when requested', async () => {
    await renderCardImage(<CardImage card={champion} size="thumb" decorative />);
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    expect(document.querySelector('img')).toHaveAttribute('alt', '');
  });

  it('renders the placeholder when image_src is null', async () => {
    await renderCardImage(<CardImage card={noImage} size="thumb" />);
    expect(screen.getByRole('img', { name: noImage.name })).toBeVisible();
    expect(document.querySelector('img')).toBeNull();
  });

  it('retries with image_src after a thumb error then falls back to placeholder', async () => {
    const card = { ...champion, image_thumb_src: '/bad-thumb.png', image_src: '/bad-full.png' };
    await renderCardImage(<CardImage card={card} size="thumb" />);
    const img = screen.getByRole('img') as HTMLImageElement;
    expect(img.src).toContain('/bad-thumb.png');

    fireEvent.error(img);
    const retried = screen.getByRole('img') as HTMLImageElement;
    expect(retried.src).toContain('/bad-full.png');

    fireEvent.error(retried);
    expect(screen.getByRole('img', { name: card.name })).toBeVisible();
    expect(document.querySelector('img')).toBeNull();
  });
});

// Owner feedback 2026-12-10 S3: every image box has one fixed size, whatever the file.
describe('CardImage fixed box (S3)', () => {
  const css = readCss(join(SRC_DIR, 'components/card/CardImage.module.css'));
  const placeholderCss = readCss(join(SRC_DIR, 'components/card/CardArtPlaceholder.module.css'));

  it('a card is a 63:88 box the image covers, so every image has the same height', () => {
    expect(declsFor(css, '.box')).toContainEqual({ prop: 'aspect-ratio', value: '63 / 88' });
    expect(declsFor(css, '.image')).toContainEqual({ prop: 'height', value: '100%' });
    expect(declsFor(css, '.image')).toContainEqual({ prop: 'width', value: '100%' });
    expect(declsFor(css, '.image')).toContainEqual({ prop: 'object-fit', value: 'cover' });
    expect(declsFor(css, '.image')).not.toContainEqual({ prop: 'height', value: 'auto' });
  });

  it('the placeholder of a card without image is the same box', () => {
    expect(declsFor(placeholderCss, '.box')).toContainEqual({
      prop: 'aspect-ratio',
      value: '63 / 88',
    });
  });

  it('a landscape box (battlefields) is 88:63', () => {
    expect(declsFor(css, ".box[data-shape='landscape']")).toContainEqual({
      prop: 'aspect-ratio',
      value: '88 / 63',
    });
  });

  it('is portrait by default', async () => {
    await renderCardImage(<CardImage card={champion} size="tile" />);
    const img = screen.getByRole('img');
    expect(img.parentElement).toHaveAttribute('data-shape', 'portrait');
  });

  it('the landscape shape turns the box and the image size', async () => {
    await renderCardImage(<CardImage card={champion} size="tile" shape="landscape" />);
    const img = screen.getByRole('img');
    expect(img.parentElement).toHaveAttribute('data-shape', 'landscape');
    expect(img).toHaveAttribute('width', '492');
    expect(img).toHaveAttribute('height', '352');
  });

  it('the placeholder keeps the landscape shape', async () => {
    await renderCardImage(<CardImage card={noImage} size="tile" shape="landscape" />);
    expect(screen.getByRole('img', { name: noImage.name })).toHaveAttribute(
      'data-shape',
      'landscape',
    );
  });
});

// Owner request 2026-12-10: the BANNED stamp is drawn over the image of a banned card.
describe('CardImage banned stamp', () => {
  const stamp = () => document.querySelector('[data-ban-stamp]');

  it('draws the stamp inside the box of a card banned now', async () => {
    await renderCardImage(<CardImage card={champion} size="tile" decorative />);
    const img = document.querySelector('img')!;
    expect(stamp()).toHaveAttribute('data-tone', 'banned');
    expect(stamp()?.parentElement).toBe(img.parentElement);
    expect(stamp()?.textContent).toContain('Banned in 1v1');
  });

  it('draws the orange stamp of an upcoming ban', async () => {
    const card = { ...noImage, image_src: '/x.png', upcoming_bans: { '2v2': '2026-11-23' } };
    await renderCardImage(<CardImage card={card} size="full" decorative />);
    expect(stamp()).toHaveAttribute('data-tone', 'upcoming');
  });

  it('draws it over the placeholder of a card without image too', async () => {
    const card = { ...noImage, bans: { '1v1': true, '2v2': true } };
    await renderCardImage(<CardImage card={card} size="thumb" decorative />);
    expect(stamp()).toHaveAttribute('data-tone', 'banned');
  });

  it('draws nothing for a card that is not banned or a card shape without bans', async () => {
    const { unmount } = await renderCardImage(<CardImage card={noImage} size="tile" />);
    expect(stamp()).toBeNull();
    unmount();
    const mini = { ...champion, bans: undefined, upcoming_bans: undefined };
    await renderCardImage(<CardImage card={mini} size="tile" />);
    expect(stamp()).toBeNull();
  });

  it('passes how much the stamp announces (the card detail lists the bans itself)', async () => {
    await renderCardImage(<CardImage card={champion} size="full" decorative banAnnounce="none" />);
    expect(stamp()).toHaveAttribute('data-tone', 'banned');
    expect(stamp()?.querySelector('.sr-only')).toBeNull();
  });

  it('the box is the positioning context of the stamp', () => {
    const css = readCss(join(SRC_DIR, 'components/card/CardImage.module.css'));
    expect(declsFor(css, '.box')).toContainEqual({ prop: 'position', value: 'relative' });
  });
});
