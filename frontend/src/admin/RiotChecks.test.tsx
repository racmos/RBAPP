import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { axe } from 'vitest-axe';
import { describe, expect, it } from 'vitest';
import { API, adminSession, ok } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

const LONG = { timeout: 10000 };
const RULES = [
  'empty_type',
  'empty_domain',
  'unit_without_might',
  'spell_with_might',
  'domain_out_of_block',
  'rarity_out_of_order',
  'champion_outside_legend_domains',
  'sibling_mismatch',
];
const BY_RULE = {
  empty_type: 1,
  empty_domain: 0,
  unit_without_might: 1,
  spell_with_might: 1,
  domain_out_of_block: 0,
  rarity_out_of_order: 0,
  champion_outside_legend_domains: 0,
  sibling_mismatch: 0,
};
const ITEMS = [
  {
    set_id: 'RAD',
    card_id: '12',
    card: 'RAD-12',
    name: 'Runeblade Anvil',
    rule: 'unit_without_might',
    message: 'A Unit without might.',
  },
  {
    set_id: 'RAD',
    card_id: '16',
    card: 'RAD-16',
    name: 'Coalesced Energy',
    rule: 'spell_with_might',
    message: 'A Spell with might 3.',
  },
  {
    set_id: 'RAD',
    card_id: '22',
    card: 'RAD-22',
    name: 'Whirling Twirligig',
    rule: 'empty_type',
    message: 'The type is empty.',
  },
];
const OVERVIEW = {
  catalog: { sets: 1, sets_without_release_date: 0, cards: 3, cards_without_image: 0 },
  riot: { pending_changes: 0, active_sets: [], last_sync: null, placeholder_sets: [] },
};

/** The Riot page's other requests, and `/admin/riot/checks` filtered like the API. */
function checksApi(pages = 1) {
  const seen: string[] = [];
  server.use(
    http.get(`${API}/auth/session`, () => adminSession()),
    http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
    http.get(`${API}/admin/sets`, () => ok([])),
    http.get(`${API}/admin/jobs`, () => ok({ items: [] })),
    http.get(`${API}/admin/riot/checks`, ({ request }) => {
      const params = new URL(request.url).searchParams;
      seen.push(params.toString());
      const rule = params.get('rule');
      const page = Number(params.get('page') ?? '1');
      const items = rule ? ITEMS.filter((item) => item.rule === rule) : ITEMS;
      return ok({
        items: page === 1 ? items : [{ ...ITEMS[0]!, card: 'RAD-99', card_id: '99' }],
        meta: {
          page,
          per_page: 50,
          total: items.length,
          pages,
          errors: 0,
          rules: RULES,
          by_rule: BY_RULE,
        },
      });
    }),
  );
  return seen;
}

describe('Riot card checks (F13-i G2)', () => {
  it('lists the findings with a link to the card, axe clean', { timeout: 30000 }, async () => {
    checksApi();
    const { container } = await renderApp({ path: '/admin/riot', width: 1280 });
    const section = await screen.findByRole('region', { name: 'Card checks' }, LONG);
    const link = await within(section).findByRole('link', { name: 'RAD-12' }, LONG);
    expect(link).toHaveAttribute('href', '/riftbound/app/admin/cards?q=RAD-12');
    expect(within(section).getByText('Runeblade Anvil')).toBeVisible();
    expect(within(section).getByText('A Unit without might.')).toBeVisible();
    expect(within(section).getByText('Unit without might')).toBeVisible();
    expect(within(section).getAllByRole('listitem')).toHaveLength(3);
    expect(await axe(container)).toHaveNoViolations();
  });

  it('filters by rule and shows the counts of every rule', { timeout: 30000 }, async () => {
    const seen = checksApi();
    await renderApp({ path: '/admin/riot', width: 1280 });
    const section = await screen.findByRole('region', { name: 'Card checks' }, LONG);
    await within(section).findByRole('link', { name: 'RAD-12' }, LONG);
    const select = within(section).getByRole('combobox', { name: 'Rule' });
    expect(within(select).getByRole('option', { name: 'All rules (3)' })).toBeInTheDocument();
    expect(
      within(select).getByRole('option', { name: 'Spell with might (1)' }),
    ).toBeInTheDocument();
    await userEvent.selectOptions(select, 'spell_with_might');
    await waitFor(() => expect(within(section).queryByRole('link', { name: 'RAD-12' })).toBeNull());
    expect(within(section).getByRole('link', { name: 'RAD-16' })).toBeVisible();
    expect(seen.at(-1)).toContain('rule=spell_with_might');
    expect(seen.at(-1)).toContain('page=1');
  });

  it('pages through the findings', { timeout: 30000 }, async () => {
    const seen = checksApi(2);
    await renderApp({ path: '/admin/riot', width: 1280 });
    const section = await screen.findByRole('region', { name: 'Card checks' }, LONG);
    await within(section).findByRole('link', { name: 'RAD-12' }, LONG);
    await userEvent.click(within(section).getByRole('button', { name: 'Next' }));
    expect(await within(section).findByRole('link', { name: 'RAD-99' }, LONG)).toBeVisible();
    expect(seen.at(-1)).toContain('page=2');
  });

  it('says No findings when every check passes', { timeout: 30000 }, async () => {
    checksApi();
    server.use(
      http.get(`${API}/admin/riot/checks`, () =>
        ok({
          items: [],
          meta: {
            page: 1,
            per_page: 50,
            total: 0,
            pages: 1,
            errors: 0,
            rules: RULES,
            by_rule: Object.fromEntries(RULES.map((rule) => [rule, 0])),
          },
        }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    const section = await screen.findByRole('region', { name: 'Card checks' }, LONG);
    expect(await within(section).findByText('No findings', undefined, LONG)).toBeVisible();
    expect(within(section).queryByRole('navigation')).toBeNull();
  });
});
