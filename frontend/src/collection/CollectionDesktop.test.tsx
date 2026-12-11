import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import { clearToasts } from '@/components/ui/toastStore';
import { collectionGroups, collectionMeta } from '@/test/fixtures/collection';
import { API, NO_PREFS, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

const LONG = { timeout: 10000 };

type Sent = { method: string; path: string; body: Record<string, unknown> | null };
const sent: Sent[] = [];

beforeEach(() => {
  clearToasts();
  sent.length = 0;
  server.events.on('request:start', async ({ request }) => {
    const path = new URL(request.url).pathname.replace(API, '');
    if (!path.startsWith('/collection') || request.method === 'GET') return;
    let body: Record<string, unknown> | null = null;
    try {
      body = (await request.clone().json()) as Record<string, unknown>;
    } catch {
      body = null;
    }
    sent.push({ method: request.method, path, body });
  });
});
afterEach(() => server.events.removeAllListeners());

function signedIn(prefs: Record<string, unknown> = NO_PREFS) {
  server.use(http.get(`${API}/auth/session`, () => signedInSession(prefs)));
}

function list(items = collectionGroups, meta: Record<string, unknown> = {}) {
  server.use(
    http.get(`${API}/collection`, () =>
      HttpResponse.json({
        success: true,
        data: { items },
        meta: { ...collectionMeta, total_groups: items.length, ...meta },
      }),
    ),
  );
}

const table = () => screen.findByRole('table', { name: 'Your collection grouped by card' }, LONG);
const row = (name: RegExp) => screen.getByRole('row', { name });

describe('CollectionDesktop at 1280 px (F3-h S1-S3)', () => {
  it('shows the facet sidebar, the toolbar, the summary band and the table by default', async () => {
    signedIn();
    await renderApp({ path: '/collection', width: 1280 });
    expect(await table()).toBeVisible();
    // sidebar with group counts
    const sidebar = screen.getByRole('complementary', { name: 'Filter collection' });
    // the groups start collapsed (feedback 2026-12-10 S12): open the two checked here
    await userEvent.click(within(sidebar).getByRole('button', { name: 'Set' }));
    await userEvent.click(within(sidebar).getByRole('button', { name: 'Rarity' }));
    // the chips come from /meta/game, which can answer after the table: wait for them
    expect(await within(sidebar).findByRole('button', { name: /OGN/ }, LONG)).toHaveTextContent(
      '3',
    );
    expect(await within(sidebar).findByRole('button', { name: /Common/ }, LONG)).toHaveTextContent(
      '2',
    );
    // toolbar
    expect(screen.getByText('3 cards')).toBeVisible();
    expect(screen.getByRole('combobox', { name: 'Sort by' })).toBeVisible();
    expect(screen.getByRole('combobox', { name: 'Per page' })).toBeVisible();
    expect(screen.getByRole('radio', { name: 'Table' })).toBeChecked();
    // summary band
    const band = screen.getByText('Cost', { selector: 'dt' }).closest('dl')!;
    expect(within(band).getByText('9.84 €')).toBeVisible();
    expect(within(band).getByText('2.40 €')).toBeVisible();
    expect(within(band).getByText(/^\+1.23 €/)).toBeVisible();
    expect(within(band).getByText('1.30 €')).toBeVisible();
    expect(within(band).getByText('12.5%')).toBeVisible();
    // the mobile layout is not there
    expect(screen.queryByRole('button', { name: 'Filters' })).toBeNull();
  }, 20000);

  it('starts in the grid when the preference says so', async () => {
    signedIn({ ...NO_PREFS, collection_view: 'grid' });
    await renderApp({ path: '/collection', width: 1280 });
    await screen.findByRole('button', { name: /Ayla/ }, LONG);
    expect(screen.queryByRole('table')).toBeNull();
    expect(screen.getByRole('radio', { name: 'Grid' })).toBeChecked();
    await userEvent.click(screen.getByRole('radio', { name: 'Table' }));
    expect(await table()).toBeVisible();
  }, 20000);

  it('writes a negative profit with a minus sign', async () => {
    signedIn();
    list(collectionGroups, { totals: { ...collectionMeta.totals, pl: -2, cost: 10 } });
    await renderApp({ path: '/collection', width: 1280 });
    await table();
    const band = screen.getByText('Cost', { selector: 'dt' }).closest('dl')!;
    expect(within(band).getByText(/^−2.00 €/)).toBeVisible();
  }, 20000);

  it('is axe clean', async () => {
    signedIn();
    const { container } = await renderApp({ path: '/collection', width: 1280 });
    await table();
    expect(await axe(container)).toHaveNoViolations();
  }, 30000);

  // Owner feedback 2026-12-10 S12: the sidebar groups look like the Cards filters, collapsed.
  it('starts with the sidebar groups collapsed, marks the filtering ones, remembers the open ones', async () => {
    signedIn();
    const { container } = await renderApp({ path: '/collection?foil=foil', width: 1280 });
    await table();
    const sidebar = screen.getByRole('complementary', { name: 'Filter collection' });
    for (const name of ['Set', 'Domain', 'Type', 'Rarity', 'On sale', 'Condition', 'Language']) {
      expect(within(sidebar).getByRole('button', { name }), name).toHaveAttribute(
        'aria-expanded',
        'false',
      );
    }
    const foil = within(sidebar).getByRole('button', { name: /^Foil/ });
    expect(foil).toHaveAccessibleName('Foil (1 active filter)');
    expect(within(sidebar).queryByRole('radiogroup')).toBeNull();
    // the panel keeps its own hide/show toggle
    expect(within(sidebar).getByRole('button', { name: 'Hide filters' })).toBeInTheDocument();
    await userEvent.click(foil);
    expect(within(sidebar).getByRole('radio', { name: 'Foil only' })).toBeChecked();
    expect(JSON.parse(window.localStorage.getItem('rb_collection_facets')!)).toEqual(['foil']);
    expect(await axe(container)).toHaveNoViolations();
  }, 30000);
});

describe('the table (F3-h S3)', () => {
  it('has a row per card with the totals and a warning for a short playset', async () => {
    signedIn();
    await renderApp({ path: '/collection', width: 1280 });
    await table();
    const ayla = row(/Ayla/);
    expect(within(ayla).getByText('Playset incomplete (2/3)')).toBeVisible();
    expect(within(ayla).getByText('4')).toBeVisible(); // copies, summed over its two lines
    expect(within(ayla).getByText('OGN')).toBeVisible();
    // the foil card shows its foil mark and no warning
    expect(within(row(/Ember Wisp/)).getByText('Foil')).toBeVisible();
    expect(within(row(/Ember Wisp/)).queryByText(/Playset/)).toBeNull();
  }, 20000);

  it('folds the lines of a card with several lines and unfolds them on request', async () => {
    signedIn();
    await renderApp({ path: '/collection', width: 1280 });
    await table();
    expect(screen.queryByRole('checkbox', { name: /line 1/ })).toBeNull();
    const expand = screen.getByRole('button', { name: "Show the lines of Ayla, Fury's Champion" });
    expect(expand).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(expand);
    expect(expand).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('checkbox', { name: /Select .*line 1/ })).toBeVisible();
    expect(screen.getByRole('checkbox', { name: /Select .*line 2/ })).toBeVisible();
    await userEvent.click(expand);
    expect(screen.queryByRole('checkbox', { name: /line 1/ })).toBeNull();
    // a single-line card has nothing to unfold
    expect(screen.queryByRole('button', { name: /Show the lines of Ember Wisp/ })).toBeNull();
  }, 20000);

  it('edits a single-line card in its own row', async () => {
    signedIn();
    await renderApp({ path: '/collection', width: 1280 });
    await table();
    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Condition: Ember Wisp' }),
      'Excellent (EX)',
    );
    await waitFor(() => expect(sent.some((r) => r.method === 'PATCH')).toBe(true), LONG);
    expect(sent.find((r) => r.method === 'PATCH')).toMatchObject({
      path: '/collection/1301',
      body: { condition: 'EX', if_updated_at: '2026-10-25T09:12:00Z' },
    });
  }, 20000);

  it('edits a line of a multi-line card in its sub-line', async () => {
    signedIn();
    await renderApp({ path: '/collection', width: 1280 });
    await table();
    await userEvent.click(
      screen.getByRole('button', { name: "Show the lines of Ayla, Fury's Champion" }),
    );
    const switchOn = screen.getByRole('switch', {
      name: /On sale: .*line 2/,
    });
    await userEvent.click(switchOn);
    await waitFor(() => expect(sent.some((r) => r.method === 'PATCH')).toBe(true), LONG);
    expect(sent.find((r) => r.method === 'PATCH')).toMatchObject({
      path: '/collection/1202',
      body: { selling: true },
    });
  }, 20000);

  it('sorts from the headers, with aria-sort', async () => {
    signedIn();
    const { where } = await renderApp({ path: '/collection', width: 1280 });
    await table();
    const nameHeader = screen.getByRole('columnheader', { name: 'Name' });
    expect(nameHeader).toHaveAttribute('aria-sort', 'none');
    expect(screen.getByRole('columnheader', { name: /No\./ })).toHaveAttribute(
      'aria-sort',
      'ascending',
    );
    await userEvent.click(within(nameHeader).getByRole('button'));
    await waitFor(() => expect(where()).toBe('/collection?sort=name'), LONG);
    await waitFor(() =>
      expect(screen.getByRole('columnheader', { name: /Name/ })).toHaveAttribute(
        'aria-sort',
        'ascending',
      ),
    );
    await userEvent.click(
      within(screen.getByRole('columnheader', { name: /Name/ })).getByRole('button'),
    );
    await waitFor(() => expect(where()).toBe('/collection?sort=name&dir=desc'), LONG);
    // a column that cannot be sorted has no button
    expect(
      within(screen.getByRole('columnheader', { name: 'Language' })).queryByRole('button'),
    ).toBeNull();
  }, 30000);

  it('changes the page size', async () => {
    signedIn();
    const { where } = await renderApp({ path: '/collection', width: 1280 });
    await table();
    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Per page' }),
      'Per page: 100',
    );
    await waitFor(() => expect(where()).toBe('/collection?per_page=100'), LONG);
  }, 20000);
});

describe('CollectionTable fits the screen (owner feedback S24 q)', () => {
  it('asks the shell for the wide width', async () => {
    signedIn();
    list();
    const { container } = await renderApp({ path: '/collection', width: 1440 });
    await screen.findByRole('table', {}, LONG);
    expect(container.querySelector('[data-width="wide"]')).toContainElement(
      screen.getByRole('table'),
    );
  }, 20000);

  it('abbreviates the long headers and keeps their full names', async () => {
    signedIn();
    list();
    await renderApp({ path: '/collection', width: 1440 });
    await screen.findByRole('table', {}, LONG);
    for (const [full, short] of [
      ['On sale', 'Sale'],
      ['Sale price', 'Sale pr.'],
      ['Profit €', 'P/L €'],
      ['Profit %', 'P/L %'],
      ['Updated', 'Upd.'],
    ]) {
      const header = screen.getByRole('columnheader', { name: new RegExp(`^${full}`) });
      expect(header, full).toHaveAttribute('title', full);
      const visible = within(header).getByText(short);
      expect(visible).toHaveAttribute('aria-hidden', 'true');
      expect(within(header).getByText(full)).toHaveClass('sr-only');
    }
    // short enough already: shown whole
    expect(screen.getByRole('columnheader', { name: 'Language' })).not.toHaveAttribute('title');
    expect(screen.getByRole('columnheader', { name: 'To sell' })).not.toHaveAttribute('title');
  }, 20000);

  it('the condition select shows the code, the empty value a dash, full names on hover', async () => {
    signedIn();
    list();
    await renderApp({ path: '/collection', width: 1440 });
    const select = await screen.findByRole('combobox', { name: 'Condition: Ember Wisp' }, LONG);
    // `label` is what the closed select and the list show; the text stays the full name
    const near = within(select).getByRole('option', { name: 'Near Mint (NM)' });
    expect(near).toHaveValue('NM');
    expect(near).toHaveAttribute('label', 'NM');
    expect(near).toHaveAttribute('title', 'Near Mint (NM)');
    const empty = select.querySelector('option[value=""]')!;
    expect(empty).toHaveAttribute('label', '—');
    expect(empty).toHaveAttribute('title', 'Not set');
    const language = screen.getByRole('combobox', { name: 'Language: Ember Wisp' });
    expect(language.querySelector('option[value=""]')).toHaveAttribute('label', '—');
    // a language shows its code too: "Simplified Chinese" made the column too wide
    const french = within(language).getByRole('option', { name: 'French' });
    expect(french).toHaveAttribute('label', 'FR');
    expect(french).toHaveAttribute('title', 'French');
  }, 20000);
});
