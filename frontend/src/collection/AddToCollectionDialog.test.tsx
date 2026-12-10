/**
 * The add to collection dialog looks like the Cards page (owner feedback 2026-12-10 S11): a
 * large dialog that fits the window, the search, the Cards filters, a grid of card tiles that
 * choose the card, and the add panel. S10: typing never crashes on a card without type or image.
 */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { join } from 'node:path';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { axe } from 'vitest-axe';
import type { CardSummary } from '@/api/types';
import modalStyles from '@/components/ui/Modal.module.css';
import { clearToasts } from '@/components/ui/toastStore';
import { openAddDialog } from '@/test/addDialog';
import { SRC_DIR, declsFor, readCss } from '@/test/css';
import { cardList, foilCommon, token } from '@/test/fixtures/cards';
import { withLocations } from '@/test/locations';
import { API } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';

type Sent = { method: string; url: URL; body: Record<string, unknown> | null };
const sent: Sent[] = [];
const cardRequests = () =>
  sent.filter((r) => r.method === 'GET' && r.url.pathname === `${API}/cards`);
const posts = () =>
  sent.filter((r) => r.method === 'POST' && r.url.pathname === `${API}/collection`);

beforeEach(() => {
  clearToasts();
  sent.length = 0;
  withLocations();
  server.events.on('request:start', async ({ request }) => {
    const url = new URL(request.url);
    const body =
      request.method === 'GET' || request.method === 'DELETE'
        ? null
        : ((await request.clone().json()) as Record<string, unknown>);
    sent.push({ method: request.method, url, body });
  });
});
afterEach(() => server.events.removeAllListeners());

const dialog = () => screen.getByRole('dialog', { name: 'Add to collection' });
const search = () => screen.getByRole('searchbox', { name: 'Search cards' });
const results = () => screen.findByRole('list', { name: 'Results' });
const tile = (name: RegExp) => screen.getByRole('button', { name, pressed: false });
const addButton = () => screen.getByRole('button', { name: 'Add' });

describe('AddToCollectionDialog look (feedback 2026-12-10 S11)', () => {
  it('is a large dialog that fills the window, with the card search focused', async () => {
    await openAddDialog();
    const element = dialog();
    expect(element).toHaveClass(modalStyles.full!, modalStyles.fullMd!);
    await waitFor(() => expect(search()).toHaveFocus());
  });

  it('fits the window without a horizontal scroll', () => {
    const css = readCss(join(SRC_DIR, 'components/ui/Modal.module.css'));
    expect(declsFor(css, '.full')).toContainEqual({
      prop: 'width',
      value: 'calc(100vw - 2 * var(--pad))',
    });
    expect(declsFor(css, '.full .surface')).toContainEqual({ prop: 'height', value: '100%' });
    const own = readCss(join(SRC_DIR, 'collection/AddToCollectionDialog.module.css'));
    for (const selector of ['.layout', '.browser', '.panel']) {
      expect(declsFor(own, selector)).toContainEqual({ prop: 'min-width', value: '0' });
    }
  });

  it('shows the cards as tiles in the Cards page grid, 50 per page', async () => {
    await openAddDialog();
    const list = await results();
    expect(within(list).getByRole('button', { name: /Ember Wisp/ })).toBeVisible();
    await waitFor(() => expect(cardRequests().length).toBeGreaterThan(0));
    const first = cardRequests()[0]!.url.searchParams;
    expect(first.get('per_page') ?? '50').toBe('50');
  });

  it('a tile chooses the card instead of opening it', async () => {
    const { where } = await openAddDialog();
    await results();
    await userEvent.click(tile(/Ember Wisp/));
    expect(screen.getByRole('button', { name: /Ember Wisp/, pressed: true })).toBeVisible();
    expect(screen.getByText('Chosen card: Ember Wisp')).toBeVisible();
    expect(where()).toBe('/collection');
    await waitFor(() => expect(addButton()).toBeEnabled());
  });

  it('pages through the results like the Cards page', async () => {
    server.use(
      http.get(`${API}/cards`, ({ request }) => {
        const page = Number(new URL(request.url).searchParams.get('page') ?? '1');
        return HttpResponse.json({
          success: true,
          data: { items: page === 1 ? [foilCommon] : [token] },
          meta: { ...cardList.meta, page, total: 60, pages: 2 },
        });
      }),
    );
    await openAddDialog();
    await results();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await screen.findByRole('button', { name: /Spark Token/ });
    expect(cardRequests().at(-1)!.url.searchParams.get('page')).toBe('2');
  });

  it('has the Cards filters, collapsed, beside the grid on a wide screen', async () => {
    await openAddDialog({ width: 1280 });
    const filters = screen.getByRole('complementary', { name: 'Filters' });
    const domain = within(filters).getByRole('button', { name: 'Domain' });
    expect(domain).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(domain);
    await userEvent.click(within(filters).getByRole('button', { name: /^Fury/ }));
    await waitFor(() =>
      expect(cardRequests().at(-1)!.url.searchParams.getAll('domain')).toEqual(['Fury']),
    );
    // the active filter shows as a chip that removes it
    expect(screen.getByRole('button', { name: 'Remove filter Fury' })).toBeVisible();
  });

  it('opens the filters from a button on a narrow screen', async () => {
    await openAddDialog({ width: 390 });
    expect(screen.queryByRole('complementary', { name: 'Filters' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /^Filters/ }));
    expect(await screen.findByRole('dialog', { name: 'Filters' })).toBeVisible();
  });
});

describe('AddToCollectionDialog keyboard', () => {
  it('Enter in the search chooses the best name match, a second Enter adds it', async () => {
    await openAddDialog();
    await waitFor(() => expect(search()).toHaveFocus());
    await userEvent.type(search(), 'ember{Enter}');
    expect(await screen.findByText('Chosen card: Ember Wisp')).toBeVisible();
    await waitFor(() => expect(addButton()).toHaveFocus());
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]!.body).toMatchObject({ set_id: 'OGN', card_id: '12' });
    // ready for the next card: the search is empty and has the focus again
    await waitFor(() => expect(search()).toHaveFocus());
    expect(search()).toHaveValue('');
  });

  it('Enter chooses the name match, not a card the search found only by its text', async () => {
    const storm = { ...foilCommon, card_id: '1', key: 'OGN-1', name: 'Relentless Storm' };
    const garen = { ...foilCommon, card_id: '4', key: 'OGN-4', name: 'Garen, Rugged' };
    server.use(
      http.get(`${API}/cards`, () =>
        HttpResponse.json({
          success: true,
          data: { items: [storm, garen] },
          meta: { ...cardList.meta, total: 2, pages: 1 },
        }),
      ),
    );
    await openAddDialog();
    await userEvent.type(search(), 'Garen{Enter}');
    expect(await screen.findByText('Chosen card: Garen, Rugged')).toBeVisible();
  });

  it('Escape closes the dialog', async () => {
    const onClose = vi.fn();
    await openAddDialog({ onClose });
    await waitFor(() => expect(search()).toHaveFocus());
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalled();
  });
});

describe('AddToCollectionDialog S10', () => {
  it('does not crash on a card without type or image while typing', async () => {
    const bare: CardSummary = {
      ...token,
      type: null as unknown as string,
      types: [],
      image_src: null,
      image_thumb_src: null,
    };
    server.use(
      http.get(`${API}/cards`, () =>
        HttpResponse.json({
          success: true,
          data: { items: [bare] },
          meta: { ...cardList.meta, total: 1, pages: 1 },
        }),
      ),
    );
    await openAddDialog();
    await userEvent.type(search(), 'po');
    expect(await screen.findByRole('button', { name: /Spark Token/ })).toBeVisible();
    expect(screen.queryByText('This screen could not be shown.')).toBeNull();
  });
});

describe('AddToCollectionDialog accessibility', () => {
  it.each([1280, 390])('has no axe violations at %i px', async (width) => {
    await openAddDialog({ width });
    await results();
    await userEvent.click(tile(/Ember Wisp/));
    expect(await axe(document.body)).toHaveNoViolations();
  });
});
