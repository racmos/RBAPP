import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import { MemoryRouter } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createI18n } from '@/i18n';
import { SRC_DIR, declsFor, readCss, rules } from '@/test/css';
import { cardDetail } from '@/test/fixtures/cards';
import { withLocations } from '@/test/locations';
import { setHover } from '@/test/viewport';
import { CardDetailView } from './CardDetailView';
import styles from './CardDetailView.module.css';

async function renderView(
  props: React.ComponentProps<typeof CardDetailView>,
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
) {
  const i18n = await createI18n();
  const { I18nextProvider } = await import('react-i18next');
  return render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>
        <I18nextProvider i18n={i18n}>
          <CardDetailView {...props} />
        </I18nextProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe('CardDetailView (F2-f S7)', () => {
  it('renders every section with the fixture', async () => {
    await renderView({ presentation: 'page', card: cardDetail });

    // Header
    expect(screen.getByRole('heading', { level: 1, name: cardDetail.name })).toBeVisible();
    expect(screen.getByText('Origins · #79')).toBeVisible();

    // Bans
    expect(screen.getByText(/1v1: banned since/)).toBeVisible();
    expect(screen.getByText(/Dominates the aggro metagame/)).toBeVisible();

    // Prices
    expect(screen.getByText('Prices')).toBeVisible();
    expect(screen.getByText('Market')).toBeVisible();
    expect(screen.getByText('Low')).toBeVisible();
    expect(screen.getByText('30-day avg.')).toBeVisible();
    expect(screen.getByText('Foil market')).toBeVisible();

    // Text
    expect(screen.getByText('Text')).toBeVisible();
    expect(screen.getByText(/Assault 2/)).toBeVisible();

    // Attributes
    expect(screen.getByText('Attributes')).toBeVisible();
    expect(screen.getByText('Energy')).toBeVisible();
    expect(screen.getByText('3')).toBeVisible();

    // My copies
    expect(screen.getByText('My copies')).toBeVisible();
    expect(screen.getByText(/You have 3 copies/)).toBeVisible();
    expect(screen.getByText('Foil')).toBeVisible();
    expect(screen.getByText(/For sale at/)).toBeVisible();

    // Printings
    expect(screen.getByText('Other printings')).toBeVisible();
    expect(screen.getByRole('link', { name: 'OGS · #12, Rare' })).toHaveAttribute(
      'href',
      '/cards/OGS/12',
    );
    // each printing shows its own non-foil market price
    expect(screen.getByRole('link', { name: 'OGS · #12, Rare' })).toHaveTextContent('3.40 €');
    expect(screen.getByRole('listitem', { current: 'page' })).toHaveAttribute(
      'aria-label',
      'OGN · #79, Rare',
    );

    // Related
    expect(screen.getByText('Related cards')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Fury Adept' })).toHaveAttribute(
      'href',
      '/cards/OGN/80',
    );

    // Decks
    expect(screen.getByText('In my decks')).toBeVisible();
    // each deck links to its page in the app (`deck_id` is the decks v2 id)
    expect(screen.getByRole('link', { name: 'Fury Chaos — 2 copies' })).toHaveAttribute(
      'href',
      '/decks/3',
    );
  });

  it('links to the collection screen filtered by this card (F3-g S2)', async () => {
    await renderView({ presentation: 'page', card: cardDetail });
    expect(screen.getByRole('link', { name: 'Manage in the collection' })).toHaveAttribute(
      'href',
      expect.stringMatching(/\/collection\?q=OGN-79$/),
    );
  });

  it('shows the empty price state when price is null', async () => {
    await renderView({
      presentation: 'page',
      card: { ...cardDetail, price: null, price_detail: null },
    });
    expect(screen.getByText('This card has no Cardmarket price yet.')).toBeVisible();
    expect(screen.queryByText('Market')).not.toBeInTheDocument();
  });

  it('hides foil market when the card is not foilable', async () => {
    await renderView({ presentation: 'page', card: { ...cardDetail, foilable: false } });
    expect(screen.queryByText('Foil market')).not.toBeInTheDocument();
  });

  it('shows the legal state when there are no bans', async () => {
    await renderView({ presentation: 'page', card: { ...cardDetail, ban_info: [] } });
    expect(screen.getByText('Legal in 1v1 and 2v2')).toBeVisible();
  });

  it('shows an upcoming ban as a notice with its date, apart from the active bans', async () => {
    await renderView({
      presentation: 'page',
      card: {
        ...cardDetail,
        bans: { '1v1': false, '2v2': false },
        ban_info: [{ mode: '1v1', since: '2026-11-23', reason: 'Radiance update', active: false }],
      },
    });
    const notice = screen.getByRole('note');
    expect(notice).toHaveTextContent('Banned in 1v1 from 23 Nov 2026');
    expect(notice).toHaveTextContent('Reason: Radiance update');
    // Legal today: no active ban line and no ban badge.
    expect(screen.getByText('Legal in 1v1 and 2v2')).toBeVisible();
    expect(screen.queryByText(/banned since/)).not.toBeInTheDocument();
    expect(screen.queryByText('Banned in 1v1')).not.toBeInTheDocument();
  });

  it('lists the active ban and the upcoming ban of another mode separately', async () => {
    await renderView({
      presentation: 'page',
      card: {
        ...cardDetail,
        bans: { '1v1': true, '2v2': false },
        ban_info: [
          { mode: '1v1', since: '2026-09-18', reason: null, active: true },
          { mode: '2v2', since: '2026-11-23', reason: null, active: false },
        ],
      },
    });
    expect(screen.getByText('Banned in 1v1')).toBeVisible();
    expect(screen.getByText('1v1: banned since 18 Sept 2026')).toBeVisible();
    expect(screen.getByRole('note')).toHaveTextContent('Banned in 2v2 from 23 Nov 2026');
    expect(screen.queryByText(/2v2: banned since/)).not.toBeInTheDocument();
    expect(screen.queryByText('Legal in 1v1 and 2v2')).not.toBeInTheDocument();
  });

  it('draws the banned stamp over the card and its printings, read only by the bans panel', async () => {
    const { container } = await renderView({
      presentation: 'page',
      card: {
        ...cardDetail,
        bans: { '1v1': true, '2v2': false },
        upcoming_bans: { '2v2': '2026-11-23' },
      },
    });
    const stamps = [...container.querySelectorAll('[data-ban-stamp]')];
    // the card image, then one per printing (they share the name, so the bans)
    expect(stamps).toHaveLength(1 + cardDetail.printings.length);
    expect(stamps.every((stamp) => stamp.getAttribute('data-tone') === 'banned')).toBe(true);
    expect(container.querySelector('[data-ban-stamp] .sr-only')).toBeNull();
    // related cards have other names: no ban data, no stamp
    const related = container.querySelector(`.${styles.relatedStrip}`);
    expect(related?.querySelector('[data-ban-stamp]') ?? null).toBeNull();
  });

  it('shows the none states for empty collections, related and decks', async () => {
    await renderView({
      presentation: 'page',
      card: { ...cardDetail, my_lines: [], related: [], in_decks: [] },
    });
    expect(screen.getByText("You don't have this card yet.")).toBeVisible();
    expect(screen.getByText('No related cards.')).toBeVisible();
    expect(screen.getByText('Not in any of your decks.')).toBeVisible();
  });

  it('names the wishlists that hold the card, each linking to its list (F3-j follow-ups)', async () => {
    await renderView({
      presentation: 'page',
      card: {
        ...cardDetail,
        in_wishlists: [
          { id: 1, name: 'Wishlist', is_default: true, qty: 2 },
          { id: 7, name: 'Trades', is_default: false, qty: 1 },
        ],
      },
    });
    const panel = screen.getByRole('region', { name: 'Wishlists' });
    expect(within(panel).getByText(/In wishlists:/)).toBeVisible();
    expect(within(panel).getByRole('link', { name: 'Wishlist (2)' })).toHaveAttribute(
      'href',
      '/collection/wishlists?list=1',
    );
    expect(within(panel).getByRole('link', { name: 'Trades (1)' })).toHaveAttribute(
      'href',
      '/collection/wishlists?list=7',
    );
  });

  it('says nothing about wishlists when no list holds the card (F3-j follow-ups)', async () => {
    await renderView({ presentation: 'page', card: { ...cardDetail, in_wishlists: [] } });
    const panel = screen.getByRole('region', { name: 'Wishlists' });
    expect(within(panel).queryByText(/In wishlists:/)).not.toBeInTheDocument();
    expect(within(panel).queryByRole('link')).not.toBeInTheDocument();
  });

  it('renders modal heading as h2 inside the wrapper', async () => {
    await renderView({ presentation: 'modal', card: cardDetail });
    expect(screen.getByRole('heading', { level: 2, name: cardDetail.name })).toBeVisible();
  });
});

// Owner feedback 2026-12-10 S8: the sheet fits the window, spaced, with its image, printing
// thumbnails and the related cards as a banner at the bottom.
describe('card detail layout (owner feedback 2026-12-10 S8)', () => {
  const css = readCss(join(SRC_DIR, 'catalog/CardDetailView.module.css'));
  const historyCss = readCss(join(SRC_DIR, 'catalog/CardPriceHistory.module.css'));

  it('follows the width of the sheet (container), never the window', () => {
    expect(declsFor(css, '.page')).toContainEqual({ prop: 'container-type', value: 'inline-size' });
    const columnRules = rules(css).filter((rule) =>
      rule.decls.some((decl) => decl.prop === 'grid-template-columns'),
    );
    expect(columnRules.length).toBeGreaterThan(1);
    for (const rule of columnRules) {
      expect(rule.atRules.some((at) => at.startsWith('media'))).toBe(false);
    }
  });

  it('no column grows past its track, so no box overlaps another', () => {
    for (const rule of rules(css)) {
      for (const decl of rule.decls.filter((d) => d.prop === 'grid-template-columns')) {
        // a bare `1fr` is `minmax(auto, 1fr)`: a wide child (the chart) widens the column
        expect(decl.value.replaceAll('minmax(0, 1fr)', '')).not.toMatch(/\b1fr\b/);
      }
    }
    for (const column of ['.columnA', '.columnB', '.columnC']) {
      expect(declsFor(css, column)).toContainEqual({ prop: 'min-width', value: '0' });
    }
    // the price chart shrinks to its column instead of pushing it
    expect(declsFor(historyCss, '.section')).toContainEqual({ prop: 'min-width', value: '0' });
    expect(declsFor(historyCss, '.chart svg')).toContainEqual({ prop: 'max-width', value: '100%' });
  });

  it('shows the card image at the full width of its column', async () => {
    await renderView({ presentation: 'modal', card: cardDetail });
    expect(declsFor(css, '.imageWrap')).not.toContainEqual({ prop: 'display', value: 'flex' });
    expect(declsFor(css, '.imageWrap > *')).toContainEqual({ prop: 'width', value: '100%' });
    const wrap = document.querySelector(`.${styles.imageWrap}`)!;
    const image = wrap.querySelector('img')!;
    expect(image).toHaveAttribute('src', cardDetail.image_src);
    expect(image.parentElement).toHaveAttribute('data-shape', 'portrait');
    expect(wrap.closest(`.${styles.columnA}`)).not.toBeNull();
  });

  it('shows a battlefield in a landscape box', async () => {
    await renderView({
      presentation: 'modal',
      card: { ...cardDetail, type: 'Battlefield', supertype: null, types: ['Battlefield'] },
    });
    const wrap = document.querySelector(`.${styles.imageWrap}`)!;
    expect(wrap.querySelector('img')!.parentElement).toHaveAttribute('data-shape', 'landscape');
  });

  it('shows a small image of each other printing beside its name', async () => {
    await renderView({ presentation: 'modal', card: cardDetail });
    expect(declsFor(css, '.printingThumb')).toContainEqual({ prop: 'width', value: '36px' });
    expect(declsFor(css, '.printingThumb')).toContainEqual({ prop: 'flex', value: 'none' });
    const link = screen.getByRole('link', { name: 'OGS · #12, Rare' });
    const thumb = link.querySelector(`.${styles.printingThumb}`)!;
    expect(thumb.querySelector('img')).toHaveAttribute(
      'src',
      '/riftbound/media/cards/ogs_thumbs/ogs_12.png',
    );
    // the thumbnail comes before the name
    expect(
      thumb.compareDocumentPosition(within(link).getByText('OGS · #12')) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it('hovering a printing thumbnail shows that printing bigger', async () => {
    setHover(true);
    await renderView({ presentation: 'modal', card: cardDetail });
    const link = screen.getByRole('link', { name: 'OGS · #12, Rare' });
    fireEvent.mouseEnter(link.querySelector(`.${styles.printingThumb}`)!);
    const zoom = screen.getByTestId('card-zoom');
    expect(zoom).toHaveAttribute('aria-hidden', 'true');
    expect(zoom.querySelector('img')).toHaveAttribute(
      'src',
      '/riftbound/media/cards/ogs/ogs_12.png',
    );
  });

  it('puts the related cards in a banner across the bottom of the sheet', async () => {
    await renderView({ presentation: 'modal', card: cardDetail });
    const grid = document.querySelector('[data-presentation="modal"]')!;
    const related = screen.getByRole('region', { name: 'Related cards' });
    expect(related.parentElement).toBe(grid);
    expect(grid.lastElementChild).toBe(related);
    expect(declsFor(css, '.related')).toContainEqual({ prop: 'grid-column', value: '1 / -1' });
    expect(declsFor(css, '.relatedStrip')).toContainEqual({ prop: 'display', value: 'flex' });
    expect(declsFor(css, '.relatedStrip')).toContainEqual({ prop: 'overflow-x', value: 'auto' });
    const tiles = within(related).getAllByRole('link');
    expect(tiles.map((tile) => tile.getAttribute('href'))).toEqual([
      '/cards/OGN/80',
      '/cards/OGN/81',
    ]);
  });

  it('says the related cards come from the decks, or from the tags when no deck has it', async () => {
    const { unmount } = await renderView({ presentation: 'modal', card: cardDetail });
    const related = screen.getByRole('region', { name: 'Related cards' });
    expect(within(related).getByText('Cards you play with this one in your decks.')).toBeVisible();
    unmount();
    await renderView({ presentation: 'modal', card: { ...cardDetail, related_source: 'tags' } });
    expect(screen.getByText('Cards that share a tag with this one.')).toBeVisible();
  });

  it('is axe clean', async () => {
    setHover(true);
    const { container } = await renderView({ presentation: 'modal', card: cardDetail });
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe('Add to collection from My copies (feedback 2026-12-10 S9, L2)', () => {
  const mine = () => screen.getByRole('region', { name: 'My copies' });

  it.each([
    ['with copies', cardDetail],
    ['without copies', { ...cardDetail, my_lines: [] }],
  ])('My copies has an "Add to collection" button %s', async (_case, card) => {
    await renderView({ presentation: 'modal', card });
    expect(within(mine()).getByRole('button', { name: 'Add to collection' })).toBeVisible();
  });

  it('opens the add dialog with this card chosen and refreshes the copies after adding', async () => {
    withLocations();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const detailKey = ['cards', 'detail', cardDetail.set_id, cardDetail.card_id];
    client.setQueryData(detailKey, cardDetail);
    await renderView({ presentation: 'modal', card: cardDetail }, client);

    await userEvent.click(within(mine()).getByRole('button', { name: 'Add to collection' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add to collection' });
    expect(within(dialog).getByText("Chosen card: Ayla, Fury's Champion")).toBeVisible();
    const add = within(dialog).getByRole('button', { name: 'Add' });
    await waitFor(() => expect(add).toBeEnabled());
    await userEvent.click(add);
    await waitFor(() => expect(client.getQueryState(detailKey)?.isInvalidated).toBe(true));
  });
});
