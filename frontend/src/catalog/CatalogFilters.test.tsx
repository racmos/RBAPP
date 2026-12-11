import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import { API, ok, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

const LONG = { timeout: 10000 };

function signedInApi() {
  server.use(http.get(`${API}/auth/session`, () => signedInSession()));
}

/** The sidebar groups start collapsed (S12): a stored choice opens them all. */
function openAllGroups() {
  window.localStorage.setItem(
    'rb_cards_facets',
    JSON.stringify([
      'set',
      'domain',
      'type',
      'supertype',
      'rarity',
      'energy',
      'power',
      'might',
      'price',
      'owned',
      'banned',
      'base',
      'text',
      'tags',
    ]),
  );
}

describe('CatalogFilters (F2-i S1)', () => {
  // Owner feedback 2026-12-10 S12: the sheet has the sidebar's collapsible groups, collapsed.
  it('opens the filter sheet below 1240 px with every group collapsed', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    const dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    expect(dialog).toBeVisible();
    expect(screen.getByRole('button', { name: 'Show 6 cards' })).toBeVisible();
    const toggles = within(dialog)
      .getAllByRole('button')
      .filter((button) => GROUP_TITLES.includes(button.textContent ?? ''));
    expect(toggles.map((button) => button.textContent)).toEqual(
      GROUP_TITLES.filter((title) => title !== 'Base printing only'),
    );
    for (const toggle of toggles) {
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      expect(toggle).toHaveAttribute('aria-controls');
    }
    expect(within(dialog).queryByRole('checkbox', { name: /Origins/ })).toBeNull();
    expect(within(dialog).queryByRole('button', { name: 'Fury (3)' })).toBeNull();
    // the base switch is named by its own label, so it stays a plain control
    expect(within(dialog).getByRole('switch', { name: 'Base printing only' })).toBeVisible();
  });

  it('opens a sheet group, remembers it in rb_cards_facets, and the stored choice wins', async () => {
    signedInApi();
    const { unmount } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    let dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Domain' }));
    expect(within(dialog).getByRole('button', { name: 'Domain' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(within(dialog).getByRole('button', { name: 'Fury (3)' })).toBeVisible();
    expect(JSON.parse(window.localStorage.getItem('rb_cards_facets')!)).toEqual(['domain']);
    unmount();
    await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    expect(within(dialog).getByRole('button', { name: 'Domain' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(within(dialog).getByRole('button', { name: 'Set' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
  }, 20000);

  it('marks a collapsed group that is filtering, in the sidebar and the sheet', async () => {
    signedInApi();
    const { unmount } = await renderApp({
      path: '/cards?domain=Fury&domain=Calm&energy_min=2',
      width: 1280,
    });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const sidebar = screen.getByTestId('catalog-sidebar');
    const domain = within(sidebar).getByRole('button', { name: /^Domain/ });
    expect(domain).toHaveAttribute('aria-expanded', 'false');
    expect(domain).toHaveAccessibleName('Domain (2 active filters)');
    expect(within(domain).getByText('2')).toBeVisible();
    expect(within(sidebar).getByRole('button', { name: /^Energy cost/ })).toHaveAccessibleName(
      'Energy cost (1 active filter)',
    );
    expect(within(sidebar).getByRole('button', { name: 'Set' })).toHaveAccessibleName('Set');
    unmount();
    await renderApp({ path: '/cards?rarity=Rare', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: /^Filters/ }));
    const dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    expect(within(dialog).getByRole('button', { name: /^Rarity/ })).toHaveAccessibleName(
      'Rarity (1 active filter)',
    );
  }, 20000);

  it('is axe clean with the groups collapsed and open, at 1280 and 390 px', async () => {
    signedInApi();
    const wide = await renderApp({ path: '/cards?domain=Fury', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(await axe(wide.container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole('button', { name: /^Domain/ }));
    expect(await axe(wide.container)).toHaveNoViolations();
    wide.unmount();
    await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    const dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    expect(await axe(dialog)).toHaveNoViolations();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Collection' }));
    expect(await axe(dialog)).toHaveNoViolations();
  }, 30000);

  it('renders in the sidebar at 1280 px and the sheet button is gone', async () => {
    signedInApi();
    const { container } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.queryByRole('button', { name: 'Filters' })).not.toBeInTheDocument();
    const sidebar = container.querySelector('[data-testid="catalog-sidebar"]');
    expect(sidebar).toBeInTheDocument();
    expect(sidebar).toHaveTextContent('Set');
  });

  // Owner feedback 2026-12-10 S12: the groups start collapsed.
  it('starts with every sidebar group collapsed', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const sidebar = screen.getByTestId('catalog-sidebar');
    const toggles = within(sidebar)
      .getAllByRole('button')
      .filter((button) => button.hasAttribute('aria-controls') && button.textContent !== '');
    const groups = toggles.filter((button) => GROUP_TITLES.includes(button.textContent ?? ''));
    expect(groups.length).toBe(GROUP_TITLES.length - 1); // the base switch has no toggle
    for (const toggle of groups) expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(within(sidebar).queryByRole('checkbox', { name: /Origins/ })).toBeNull();
  });

  it('opens and closes a sidebar group with aria-expanded and remembers the state', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const setButton = screen.getByRole('button', { name: 'Set' });
    expect(setButton).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(setButton);
    await waitFor(() => expect(setButton).toHaveAttribute('aria-expanded', 'true'));
    expect(JSON.parse(window.localStorage.getItem('rb_cards_facets')!)).toEqual(['set']);
    await userEvent.click(setButton);
    await waitFor(() => expect(setButton).toHaveAttribute('aria-expanded', 'false'));
    expect(JSON.parse(window.localStorage.getItem('rb_cards_facets')!)).toEqual([]);
  });

  it('a stored choice wins over the collapsed default', async () => {
    window.localStorage.setItem('rb_cards_facets', JSON.stringify(['set', 'rarity']));
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByRole('button', { name: 'Set' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('button', { name: 'Rarity' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('button', { name: 'Domain' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
  });

  it('treats invalid rb_cards_facets as all collapsed', async () => {
    window.localStorage.setItem('rb_cards_facets', 'not-json');
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByRole('button', { name: 'Set' })).toHaveAttribute('aria-expanded', 'false');
  });

  it('shows one "Clear filters", in the active filters row, not in the sidebar (S24 r)', async () => {
    signedInApi();
    const { where, container } = await renderApp({ path: '/cards?domain=Fury', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const sidebar = container.querySelector('[data-testid="catalog-sidebar"]')!;
    const clear = screen.getByRole('button', { name: 'Clear filters' });
    expect(sidebar.contains(clear)).toBe(false);
    expect(screen.getByRole('list', { name: /active filters?/ })).toBeInTheDocument();
    await userEvent.click(clear);
    await waitFor(() => expect(where()).toBe('/cards'), LONG);
    await waitFor(
      () => expect(screen.queryByRole('button', { name: 'Clear filters' })).toBeNull(),
      LONG,
    );
  });

  it('keeps facet counts readable while a request is in flight (aria-busy)', async () => {
    signedInApi();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.get(`${API}/cards`, async () => {
        await gate;
        return HttpResponse.json(
          {
            success: true,
            data: { items: [] },
            meta: { page: 1, per_page: 48, total: 0, pages: 0, facets: {}, price_as_of: null },
          },
          { status: 200 },
        );
      }),
    );
    await renderApp({ path: '/cards?q=delay', width: 1280 });
    const sidebar = await screen.findByTestId('catalog-sidebar');
    await waitFor(() => expect(sidebar).toHaveAttribute('aria-busy', 'true'), LONG);
    release();
    await waitFor(() => expect(sidebar).not.toHaveAttribute('aria-busy'), LONG);
  });
});

/** The group is named by an element on screen, not by an `aria-label` alone. */
function expectVisibleLabel(group: HTMLElement) {
  const label = document.getElementById(group.getAttribute('aria-labelledby') ?? '');
  expect(label).not.toBeNull();
  expect(label!.closest('.sr-only')).toBeNull();
  expect(label).toBeVisible();
}

/** The elements that show `text` on screen (an `sr-only` copy only names a control). */
function shown(container: HTMLElement, text: string): HTMLElement[] {
  return within(container)
    .queryAllByText(text, { exact: true })
    .filter((element) => !element.closest('.sr-only'));
}

const GROUP_TITLES = [
  'Set',
  'Domain',
  'Type',
  'Supertype',
  'Rarity',
  'Energy cost',
  'Power',
  'Might',
  'Price (€)',
  'Collection',
  'Bans',
  'Base printing only',
  'Card text',
  'Tags',
];

describe('CatalogFilters headings (owner feedback S18 g)', () => {
  it('shows one heading per sidebar group and keeps every control named', async () => {
    openAllGroups();
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const sidebar = screen.getByTestId('catalog-sidebar');
    for (const title of GROUP_TITLES) {
      expect(shown(sidebar, title), title).toHaveLength(1);
    }
    for (const name of ['Domain', 'Type', 'Supertype', 'Rarity', 'Energy cost']) {
      expect(within(sidebar).getByRole('group', { name })).toBeInTheDocument();
    }
    expect(within(sidebar).getByRole('combobox', { name: 'Bans' })).toBeInTheDocument();
    expect(within(sidebar).getByRole('searchbox', { name: 'Card text' })).toBeVisible();
    expect(within(sidebar).getByRole('switch', { name: 'Base printing only' })).toBeVisible();
    // the heading names the owned tri-state; the domain match shows its own label (S24)
    expect(within(sidebar).getByRole('radiogroup', { name: 'Collection' })).toBeVisible();
    expectVisibleLabel(within(sidebar).getByRole('radiogroup', { name: 'Match' }));
  });

  it('shows what each tri-state of the sheet filters (owner feedback S24)', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    const dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Collection' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Domain' }));
    // the group heading names the owned tri-state (S12: one visible heading per group)
    const owned = within(dialog).getByRole('radiogroup', { name: 'Collection' });
    expectVisibleLabel(owned);
    expect(document.getElementById(owned.getAttribute('aria-labelledby')!)!.closest('button')).toBe(
      within(dialog).getByRole('button', { name: 'Collection' }),
    );
    expectVisibleLabel(within(dialog).getByRole('radiogroup', { name: 'Match' }));
  });

  it('names each sheet group once and translates the base types', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    const dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    for (const title of ['Domain', 'Type', 'Supertype', 'Rarity']) {
      await userEvent.click(within(dialog).getByRole('button', { name: title }));
    }
    for (const title of ['Domain', 'Type', 'Supertype', 'Rarity']) {
      expect(shown(dialog, title), title).toHaveLength(1);
    }
    const types = within(dialog).getByRole('group', { name: 'Type' });
    expect(within(types).getByRole('button', { name: /^Unit/ })).toBeInTheDocument();
    // base values only: no raw compound type such as "Champion Unit"
    expect(within(types).queryByText(/Champion/)).not.toBeInTheDocument();
    expect(
      within(types).queryByRole('button', { name: /^(Champion|Signature|Token|Basic) / }),
    ).toBeNull();
  });
});

describe('CatalogFilters numeric ranges', () => {
  it('keeps the digits typed while the URL waits for the debounce', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    const dialog = await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Energy cost' }));
    const energy = within(dialog).getByRole('group', { name: 'Energy cost' });
    const min = within(energy).getByLabelText('Min');
    await userEvent.type(min, '12');
    expect(min).toHaveValue(12);
    await waitFor(() => expect(where()).toBe('/cards?energy_min=12'), LONG);
    expect(min).toHaveValue(12);
  }, 15000);
});

describe('CatalogFilters set order (owner feedback S19)', () => {
  it('lists the sets newest first and the sets without a date last', async () => {
    openAllGroups();
    signedInApi();
    server.use(
      http.get(`${API}/meta/game`, () =>
        ok({
          modes: ['1v1', '2v2'],
          domains: ['Fury'],
          types: ['Unit'],
          supertypes: ['Champion'],
          rarities: ['Common'],
          sets: [
            { id: 'OGN', name: 'Origins', released_on: '2024-01-15', card_count: 6 },
            { id: 'NOD', name: 'No date', released_on: null, card_count: 0 },
            { id: 'VEN', name: 'Vendetta', released_on: '2026-08-01', card_count: 166 },
            { id: 'OGS', name: 'Proving Grounds', released_on: '2024-03-01', card_count: 24 },
          ],
          price: { provider: 'cardmarket', currency: 'EUR', updated_on: null },
          rules: {},
          conditions: ['NM'],
          languages: ['English'],
        }),
      ),
    );
    const { container } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const sidebar = container.querySelector<HTMLElement>('[data-testid="catalog-sidebar"]')!;
    await within(sidebar).findByRole('checkbox', { name: /Vendetta/ }, LONG);
    const names = within(sidebar)
      .getAllByRole('checkbox')
      .map((box) => box.getAttribute('aria-label') ?? box.closest('label')?.textContent ?? '')
      .filter((name) => /Origins|No date|Vendetta|Proving/.test(name))
      .map((name) => name.replace(/ \(.*\)$/, ''));
    expect(names).toEqual(['Vendetta', 'Proving Grounds', 'Origins', 'No date']);
  });
});
