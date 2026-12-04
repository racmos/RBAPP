import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { axe } from 'vitest-axe';
import { describe, expect, it } from 'vitest';
import { API, adminSession, ok } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

// F13-i G4 S3: the changes both reference snapshots agree with carry `reference: true` (computed
// on read); the page marks them and filters them with `?reference=true`.
const BASE = {
  image_src: null,
  status: 'pending',
  detected_at: '2026-12-01T12:00:00',
  job_id: 4,
  decided_at: null,
  decided_by: null,
};
const FROM_REFERENCES = [
  {
    ...BASE,
    id: 11,
    set_id: 'RAD',
    card_id: '106',
    card_name: 'Radiant Unit',
    field: 'rbcar_domain',
    old_value: 'Fury',
    new_value: 'Chaos',
    reference: true,
  },
  {
    ...BASE,
    id: 12,
    set_id: 'RAD',
    card_id: '7',
    card_name: 'Seventh Unit',
    field: 'rbcar_might',
    old_value: '4',
    new_value: '3',
    reference: true,
  },
];
const OTHER = {
  ...BASE,
  id: 13,
  set_id: 'OGN',
  card_id: '2',
  card_name: 'Beta Spell',
  field: 'rbcar_name',
  old_value: 'Beta Spell',
  new_value: 'Beta Spell!',
  reference: false,
};
const LONG = { timeout: 10000 };

function page(items: unknown[]) {
  return {
    items,
    meta: {
      page: 1,
      per_page: 50,
      total: items.length,
      pages: 1,
      counts: { pending: 3, approved: 0, rejected: 0, obsolete: 0 },
    },
  };
}

function changesApi(requested: string[] = [], posted: unknown[] = []) {
  server.use(
    http.get(`${API}/auth/session`, () => adminSession()),
    http.get(`${API}/admin/sets`, () => ok([])),
    http.get(`${API}/admin/riot/changes`, ({ request }) => {
      const search = new URL(request.url).searchParams;
      requested.push(search.toString());
      return ok(
        page(search.get('reference') === 'true' ? FROM_REFERENCES : [...FROM_REFERENCES, OTHER]),
      );
    }),
    http.post(`${API}/admin/riot/changes/bulk`, async ({ request }) => {
      posted.push(await request.json());
      return ok({
        results: [],
        counts: { approved: 2, rejected: 0, stale: 0, decided: 0, not_found: 0 },
      });
    }),
  );
}

describe('ChangesPage: reference proposals (F13-i G4)', () => {
  it('marks the rows both references agree with in the table', { timeout: 30000 }, async () => {
    changesApi();
    const { container } = await renderApp({ path: '/admin/riot/changes', width: 1280 });
    const table = await screen.findByRole('table', { name: 'Detected changes' }, LONG);
    const rows = within(table).getAllByRole('row').slice(1);
    expect(within(rows[0]).getByText('Both references agree')).toBeVisible();
    expect(within(rows[1]).getByText('Both references agree')).toBeVisible();
    expect(within(rows[2]).queryByText('Both references agree')).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it('marks them on a phone too', { timeout: 30000 }, async () => {
    changesApi();
    const { container } = await renderApp({ path: '/admin/riot/changes', width: 390 });
    await screen.findByRole('heading', { name: 'Radiant Unit' }, LONG);
    const cards = screen.getAllByRole('article');
    expect(within(cards[0]).getByText('Both references agree')).toBeVisible();
    expect(within(cards[2]).queryByText('Both references agree')).toBeNull();
    expect(await axe(container)).toHaveNoViolations();
  });

  it(
    'the "From references" chip filters in the URL and the request, and the page bulk approves that batch',
    { timeout: 30000 },
    async () => {
      const requested: string[] = [];
      const posted: unknown[] = [];
      changesApi(requested, posted);
      const { container, router } = await renderApp({
        path: '/admin/riot/changes?page=2',
        width: 1280,
      });
      await screen.findByRole('table', { name: 'Detected changes' }, LONG);
      const chip = screen.getByRole('button', { name: 'From references' });
      expect(chip).toHaveAttribute('aria-pressed', 'false');

      await userEvent.click(chip);
      await waitFor(() => expect(router.state.location.search).toBe('?reference=true'), LONG);
      await waitFor(
        () => expect(new URLSearchParams(requested.at(-1)).get('reference')).toBe('true'),
        LONG,
      );
      await waitFor(() => expect(screen.queryByText('Beta Spell')).toBeNull(), LONG);
      expect(screen.getByRole('button', { name: 'From references' })).toHaveAttribute(
        'aria-pressed',
        'true',
      );
      expect(await axe(container)).toHaveNoViolations();

      await userEvent.click(
        screen.getByRole('checkbox', { name: 'Select the pending ones on this page' }),
      );
      await userEvent.click(screen.getByRole('button', { name: 'Approve selected' }));
      const dialog = await screen.findByRole('dialog', undefined, LONG);
      await userEvent.click(within(dialog).getByRole('button', { name: 'Approve selected' }));
      await waitFor(() => expect(posted).toHaveLength(1), LONG);
      expect(posted[0]).toEqual({ ids: [11, 12], action: 'approve' });

      await userEvent.click(screen.getByRole('button', { name: 'From references' }));
      await waitFor(() => expect(router.state.location.search).toBe(''), LONG);
      await waitFor(
        () => expect(new URLSearchParams(requested.at(-1)).get('reference')).toBeNull(),
        LONG,
      );
    },
  );

  it(
    'with the filter on and nothing left, the empty state names the filters',
    { timeout: 30000 },
    async () => {
      server.use(
        http.get(`${API}/auth/session`, () => adminSession()),
        http.get(`${API}/admin/sets`, () => ok([])),
        http.get(`${API}/admin/riot/changes`, () => ok(page([]))),
      );
      await renderApp({ path: '/admin/riot/changes?reference=true', width: 1280 });
      expect(
        await screen.findByText('No changes match these filters.', undefined, LONG),
      ).toBeVisible();
      expect(screen.getByRole('button', { name: 'From references' })).toHaveAttribute(
        'aria-pressed',
        'true',
      );
    },
  );
});
