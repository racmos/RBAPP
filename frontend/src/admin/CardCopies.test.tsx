import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { axe } from 'vitest-axe';
import { describe, expect, it } from 'vitest';
import { API, adminSession, failure, ok } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

/** F13-i G5: after fixing a base card, the editor offers the same fix to its copies. */
const BASE = {
  set_id: 'RAD',
  card_id: '41',
  key: 'RAD-41',
  name: 'Glimmer',
  domain: 'Chaos',
  type: 'Spell',
  tags: null,
  energy: 2,
  power: null,
  might: null,
  ability: 'Draw.',
  rarity: 'Common',
  artist: null,
  image: null,
  image_url: null,
  image_src: null,
  has_image: false,
};
const PROMO = { ...BASE, set_id: 'RADX', key: 'RADX-41' };
const SETS = [
  {
    id: 'RAD',
    name: 'Radiance',
    release_date: '2026-11-01',
    card_count: 2,
    declared_count: 2,
    window: 'monthly',
    next_run_at: null,
  },
];
const copyOf = (overrides: Record<string, unknown> = {}) => ({
  set_id: 'RADX',
  card_id: '41',
  name: 'Glimmer',
  type: 'Spell',
  domain: 'Chaos',
  tags: null,
  energy: 2,
  power: null,
  might: null,
  ability: 'Draw.',
  rarity: 'Common',
  artist: null,
  image_src: null,
  ...overrides,
});
const COPIES = [
  copyOf(),
  copyOf({ set_id: 'PLAT', card_id: 'rad41' }),
  copyOf({ set_id: 'RADX', card_id: '41b', name: 'Glimmer alt', domain: 'Mind' }),
];

type Options = {
  copies?: unknown[];
  applyStatus?: number;
  answer?: unknown;
};

function api({ copies = COPIES, applyStatus = 200, answer }: Options = {}) {
  const state = { copiesAsked: [] as string[], applied: [] as unknown[] };
  server.use(
    http.get(`${API}/auth/session`, () => adminSession()),
    http.get(`${API}/admin/cards`, () =>
      ok({ items: [BASE, PROMO], meta: { page: 1, per_page: 50, total: 2, pages: 1 } }),
    ),
    http.get(`${API}/admin/sets`, () => ok(SETS)),
    http.get(`${API}/admin/overview`, () => ok({ catalog: {}, riot: { pending_changes: 0 } })),
    http.patch(`${API}/admin/cards/:set/:id`, async ({ params, request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      const card = params.set === 'RADX' ? PROMO : BASE;
      return ok({ ...card, ...body });
    }),
    http.get(`${API}/admin/cards/:set/:id/copies`, ({ params }) => {
      state.copiesAsked.push(`${String(params.set)}-${String(params.id)}`);
      return ok({ items: copies });
    }),
    http.post(`${API}/admin/cards/RAD/41/copies/apply`, async ({ request }) => {
      const body = (await request.json()) as {
        copies: { set_id: string; card_id: string }[];
        changes: { field: string }[];
      };
      state.applied.push(body);
      if (applyStatus !== 200)
        return failure(applyStatus, { error: 'Server error', message: 'It broke.' });
      return ok(
        answer ?? {
          applied: body.copies.flatMap((one) =>
            body.changes.map((change) => ({ ...one, field: change.field })),
          ),
          skipped: [],
        },
      );
    }),
  );
  return state;
}

async function fixDomain(width: number, setName = 'Edit Glimmer', index = 0) {
  await renderApp({ path: '/admin/cards', width });
  if (width >= 860) {
    await userEvent.click((await screen.findAllByRole('button', { name: setName }))[index]!);
  } else {
    await userEvent.click((await screen.findAllByRole('button', { name: /Glimmer/ }))[index]!);
  }
  const domain = await screen.findByLabelText('Domain');
  await userEvent.clear(domain);
  await userEvent.type(domain, 'Fury');
  await userEvent.click(screen.getByRole('button', { name: 'Save' }));
}

const offer = () => screen.findByRole('dialog', { name: 'Apply the same change to 2 copies?' });

describe('Card copies offer (F13-i G5)', () => {
  it.each([1280, 390])(
    'lists only the copies with the old value, pre-checked, axe-clean at %i px',
    async (width) => {
      const state = api();
      await fixDomain(width);
      const dialog = await offer();
      expect(state.copiesAsked).toEqual(['RAD-41']);
      const boxes = within(dialog).getAllByRole('checkbox');
      expect(boxes).toHaveLength(2);
      for (const box of boxes) expect(box).toBeChecked();
      expect(within(dialog).getByRole('checkbox', { name: 'RADX-41 Glimmer' })).toBeVisible();
      expect(within(dialog).getByRole('checkbox', { name: 'PLAT-rad41 Glimmer' })).toBeVisible();
      expect(within(dialog).queryByText(/Glimmer alt/)).not.toBeInTheDocument();
      expect(within(dialog).getAllByText('Domain: Chaos → Fury')).toHaveLength(2);
      expect(await axe(dialog)).toHaveNoViolations();
    },
  );

  it('applies to the selected copies and says how many were updated', async () => {
    const state = api();
    await fixDomain(1280);
    const dialog = await offer();
    await userEvent.click(within(dialog).getByRole('checkbox', { name: 'PLAT-rad41 Glimmer' }));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Apply to selected' }));
    expect((await screen.findAllByText('Updated 1 copy.')).length).toBeGreaterThan(0);
    expect(state.applied).toEqual([
      {
        changes: [{ field: 'domain', old: 'Chaos', new: 'Fury' }],
        copies: [{ set_id: 'RADX', card_id: '41' }],
      },
    ]);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('reports the copies skipped because they changed meanwhile', async () => {
    api({
      answer: {
        applied: [{ set_id: 'RADX', card_id: '41', field: 'domain' }],
        skipped: [{ set_id: 'PLAT', card_id: 'rad41', field: 'domain', reason: 'changed' }],
      },
    });
    await fixDomain(1280);
    const dialog = await offer();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Apply to selected' }));
    expect(
      (await screen.findAllByText('Updated 1 copy. 1 skipped, they changed meanwhile.')).length,
    ).toBeGreaterThan(0);
  });

  it('"Not now" closes the offer without writing', async () => {
    const state = api();
    await fixDomain(1280);
    const dialog = await offer();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Not now' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(state.applied).toEqual([]);
  });

  it('nothing selected: Apply is disabled', async () => {
    api();
    await fixDomain(1280);
    const dialog = await offer();
    for (const box of within(dialog).getAllByRole('checkbox')) await userEvent.click(box);
    expect(within(dialog).getByRole('button', { name: 'Apply to selected' })).toBeDisabled();
  });

  it('a failure keeps the offer open with the error', async () => {
    api({ applyStatus: 500 });
    await fixDomain(1280);
    const dialog = await offer();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Apply to selected' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('It broke.');
    expect(
      screen.getByRole('dialog', { name: 'Apply the same change to 2 copies?' }),
    ).toBeVisible();
    for (const box of within(dialog).getAllByRole('checkbox')) expect(box).toBeChecked();
  });

  it('no offer when no copy holds the old value', async () => {
    const state = api({ copies: [copyOf({ domain: 'Mind' })] });
    await fixDomain(1280);
    expect((await screen.findAllByText('Card saved.')).length).toBeGreaterThan(0);
    await waitFor(() => expect(state.copiesAsked).toEqual(['RAD-41']));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('a copy that is edited is never asked for copies', async () => {
    const state = api();
    await fixDomain(1280, 'Edit Glimmer', 1);
    expect((await screen.findAllByText('Card saved.')).length).toBeGreaterThan(0);
    expect(state.copiesAsked).toEqual([]);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('a save that changes no synced field asks for nothing', async () => {
    const state = api();
    await renderApp({ path: '/admin/cards', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: 'Edit Glimmer' }))[0]!);
    await userEvent.click(await screen.findByRole('button', { name: 'Save' }));
    expect((await screen.findAllByText('Card saved.')).length).toBeGreaterThan(0);
    expect(state.copiesAsked).toEqual([]);
  });

  it('keyboard: Space toggles a copy and Enter applies', async () => {
    const state = api();
    await fixDomain(1280);
    const dialog = await offer();
    const plat = within(dialog).getByRole('checkbox', { name: 'PLAT-rad41 Glimmer' });
    plat.focus();
    await userEvent.keyboard(' ');
    expect(plat).not.toBeChecked();
    within(dialog).getByRole('button', { name: 'Apply to selected' }).focus();
    await userEvent.keyboard('{Enter}');
    expect((await screen.findAllByText('Updated 1 copy.')).length).toBeGreaterThan(0);
    expect(state.applied).toHaveLength(1);
  });
});
