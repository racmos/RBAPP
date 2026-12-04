import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { axe } from 'vitest-axe';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { API, adminSession, failure, ok } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

const OVERVIEW = {
  catalog: { sets: 1, sets_without_release_date: 0, cards: 1, cards_without_image: 0 },
  riot: {
    pending_changes: 2,
    active_sets: [
      {
        id: 'OGN',
        name: 'Origins',
        window: 'pre_release',
        next_run_at: '2030-01-01T08:00:00+01:00',
      },
    ],
    last_sync: {
      job_id: 3,
      status: 'success',
      finished_at: '2030-01-01T12:00:00',
      trigger: 'manual',
    },
    placeholder_sets: [],
  },
};
const SETS = [
  {
    id: 'OGN',
    name: 'Origins',
    release_date: '2026-01-01',
    card_count: 1,
    declared_count: 1,
    window: 'pre_release',
    next_run_at: '2030-01-01T08:00:00+01:00',
  },
];

function riotApi() {
  server.use(
    http.get(`${API}/auth/session`, () => adminSession()),
    http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
    http.get(`${API}/admin/sets`, () => ok(SETS)),
    http.get(`${API}/admin/jobs`, () => ok({ items: [] })),
  );
}

// The card checks section (F13-i G2, RiotChecks.test.tsx) loads with the page.
const NO_CHECKS = {
  items: [],
  meta: { page: 1, per_page: 50, total: 0, pages: 1, errors: 0, rules: [], by_rule: {} },
};

beforeEach(() => {
  server.use(http.get(`${API}/admin/riot/checks`, () => ok(NO_CHECKS)));
});

afterEach(() => {
  vi.useRealTimers();
});

describe('RiotPage (F13-f S9)', () => {
  it(
    'shows active sets, syncs one set and polls the job until success',
    { timeout: 30000 },
    async () => {
      const user = userEvent.setup();
      vi.useRealTimers();
      const jobs: Record<number, { status: string }> = { 9: { status: 'running' } };
      server.use(
        http.get(`${API}/auth/session`, () => adminSession()),
        http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
        http.get(`${API}/admin/sets`, () => ok(SETS)),
        http.get(`${API}/admin/jobs`, () => ok({ items: [] })),
        http.post(`${API}/admin/riot/sync`, async () => ok({ job_id: 9 }, 202)),
        http.get(`${API}/admin/jobs/9`, () => {
          if (jobs[9].status === 'running') {
            jobs[9].status = 'success';
            return ok({
              id: 9,
              kind: 'riot_sync',
              status: 'running',
              requested_by: 'root',
              requested_at: null,
              started_at: null,
              finished_at: null,
              message: null,
              params: {},
              result: { trigger: 'manual', sets: [] },
            });
          }
          return ok({
            id: 9,
            kind: 'riot_sync',
            status: 'success',
            requested_by: 'root',
            requested_at: null,
            started_at: null,
            finished_at: '2030-01-01T12:00:00',
            message: null,
            params: {},
            result: { trigger: 'manual', sets: [] },
          });
        }),
      );
      const { container } = await renderApp({ path: '/admin/riot', width: 1280 });
      expect(
        await screen.findByRole('heading', { name: 'Riot sync' }, { timeout: 10000 }),
      ).toBeVisible();
      expect(await screen.findByText('OGN')).toBeVisible();
      await user.click(screen.getByRole('checkbox', { name: 'OGN' }));
      await user.click(screen.getByRole('button', { name: 'Sync now' }));
      expect(await screen.findByText('Running')).toBeVisible();
      expect(await screen.findByText('Finished', undefined, { timeout: 15000 })).toBeVisible();
      expect(await axe(container)).toHaveNoViolations();
    },
  );

  it('job_running shows the translated error', async () => {
    riotApi();
    server.use(
      http.post(`${API}/admin/riot/sync`, () =>
        failure(409, { message: 'busy', code: 'job_running' }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click(await screen.findByRole('button', { name: 'Sync now' }));
    expect(
      await screen.findByText('A sync is already running. Wait until it finishes.'),
    ).toBeVisible();
  });

  it('recent runs open their JobStatus in a modal', async () => {
    const recent = {
      id: 3,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/3`, () =>
        ok({ ...recent, params: { trigger: 'manual' }, result: { trigger: 'manual', sets: [] } }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Finished')).toBeVisible();
  });

  it('the job detail names the gallery cards the sync skipped', async () => {
    const recent = {
      id: 5,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    const sets = [{ set_id: 'RAD', inserted: 17, applied: 0, proposed: 0, unchanged: 1 }];
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/5`, () =>
        ok({
          ...recent,
          params: { trigger: 'manual' },
          result: {
            trigger: 'manual',
            gallery: { cards: 18, unparsed: 12, unparsed_ids: ['nomatch', 'x'], set_codes: [] },
            sets,
          },
        }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('12 gallery cards were skipped: nomatch, x…')).toBeVisible();
    expect(within(dialog).getByText(/RAD: 17 new/)).toBeVisible();
  });

  it('the job detail shows the locked fields and the card check warnings', async () => {
    const recent = {
      id: 8,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    const sets = [
      {
        set_id: 'RAD',
        inserted: 0,
        applied: 0,
        proposed: 0,
        unchanged: 2,
        locked: 3,
        warnings: [
          { card: 'RAD-12', rule: 'unit_without_might', message: 'A Unit without might.' },
          { card: 'RAD-16', rule: 'spell_with_might', message: 'A Spell with might 3.' },
        ],
        warnings_total: 25,
        warnings_error: 0,
      },
      {
        set_id: 'OGN',
        inserted: 0,
        applied: 0,
        proposed: 0,
        unchanged: 1,
        locked: 0,
        warnings: [],
        warnings_total: 0,
        warnings_error: 0,
      },
    ];
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/8`, () =>
        ok({
          ...recent,
          params: { trigger: 'manual' },
          result: { trigger: 'manual', sets, locked: 3, warnings_total: 25, warnings_error: 0 },
        }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('3 locked fields were kept')).toBeVisible();
    expect(within(dialog).getByText('RAD: 25 card check warnings')).toBeVisible();
    expect(
      within(dialog).getByText('RAD-12 · Unit without might: A Unit without might.'),
    ).toBeVisible();
    expect(within(dialog).getByText('and 23 more')).toBeVisible();
    expect(within(dialog).queryByText(/OGN: .* warning/)).toBeNull();
  });

  it('the job detail shows the reference cross-check (F13-i G4)', async () => {
    const recent = {
      id: 9,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    const results: Record<string, unknown>[] = [
      { reference: 'ok', held_by_reference: 2, reference_proposed: 5, reference_error: 1 },
      { reference: 'stale', held_by_reference: 0, reference_proposed: 0, reference_error: 0 },
      { reference: 'none', held_by_reference: 0, reference_proposed: 0, reference_error: 0 },
    ];
    let round = 0;
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/9`, () =>
        ok({
          ...recent,
          params: { trigger: 'manual' },
          result: { trigger: 'manual', sets: [], locked: 0, ...results[round] },
        }),
      ),
    );
    const { queryClient } = await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(
      await within(dialog).findByText('Reference check: 2 held, 5 proposed, 1 failed check'),
    ).toBeVisible();
    expect(
      within(dialog).getByRole('link', { name: 'Review the reference changes' }),
    ).toHaveAttribute('href', '/riftbound/app/admin/riot/changes?reference=true');
    expect(await axe(dialog)).toHaveNoViolations();

    round = 1;
    await queryClient.invalidateQueries({ queryKey: ['admin', 'jobs', 9] });
    expect(
      await within(dialog).findByText(
        'Reference check skipped: a reference snapshot is older than 30 days.',
      ),
    ).toBeVisible();
    round = 2;
    await queryClient.invalidateQueries({ queryKey: ['admin', 'jobs', 9] });
    expect(
      await within(dialog).findByText(
        'Reference check skipped: a reference snapshot is missing or unreadable.',
      ),
    ).toBeVisible();
    expect(within(dialog).queryByRole('link', { name: 'Review the reference changes' })).toBeNull();
  });

  it('the job detail of an older run has no locked or warnings lines', async () => {
    const recent = {
      id: 10,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/10`, () =>
        ok({
          ...recent,
          params: { trigger: 'manual' },
          result: {
            trigger: 'manual',
            sets: [{ set_id: 'RAD', inserted: 1, applied: 0, proposed: 0, unchanged: 0 }],
          },
        }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/RAD: 1 new/)).toBeVisible();
    expect(within(dialog).queryByText(/locked/)).toBeNull();
    expect(within(dialog).queryByText(/warning/)).toBeNull();
    expect(within(dialog).queryByText(/Reference check/)).toBeNull();
  });

  it('the job detail of a run that skipped one card without an id', async () => {
    const recent = {
      id: 6,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/6`, () =>
        ok({
          ...recent,
          params: { trigger: 'manual' },
          result: {
            trigger: 'manual',
            gallery: { cards: 1, unparsed: 1, unparsed_ids: [], set_codes: [] },
            sets: [],
          },
        }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('1 gallery card was skipped')).toBeVisible();
  });

  it('the job detail says nothing about skipped cards when none was skipped', async () => {
    const recent = {
      id: 7,
      kind: 'riot_sync',
      status: 'success',
      requested_by: 'root',
      requested_at: null,
      started_at: null,
      finished_at: '2030-01-01T12:00:00',
      message: null,
    };
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
      http.get(`${API}/admin/jobs/7`, () =>
        ok({
          ...recent,
          params: { trigger: 'manual' },
          result: {
            trigger: 'manual',
            gallery: { cards: 1, unparsed: 0, unparsed_ids: [], set_codes: [] },
            sets: [],
          },
        }),
      ),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await userEvent.click((await screen.findAllByRole('button', { name: /Manual/ }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Finished')).toBeVisible();
    expect(within(dialog).queryByText(/skipped/)).toBeNull();
  });

  it("shows run and release times in the reader's time, not as raw UTC text", async () => {
    const recent = {
      id: 4,
      kind: 'riot_sync',
      status: 'queued',
      requested_by: 'root',
      requested_at: '2030-01-01T12:00:00',
      started_at: null,
      finished_at: null,
      message: null,
    };
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [recent] })),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await waitFor(() => expect(screen.getAllByText(/1 Jan 2030/)).toHaveLength(2));
    expect(screen.queryByText('2030-01-01T12:00:00')).toBeNull();
    expect(screen.queryByText('2030-01-01T08:00:00+01:00')).toBeNull();
  });

  it('no active sets shows the empty hint', async () => {
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () =>
        ok({ ...OVERVIEW, riot: { ...OVERVIEW.riot, active_sets: [] } }),
      ),
      http.get(`${API}/admin/sets`, () => ok(SETS)),
      http.get(`${API}/admin/jobs`, () => ok({ items: [] })),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    expect(await screen.findByText('No set is close to its release.')).toBeVisible();
  });
});

describe('RiotPage set order (owner feedback S19)', () => {
  it('the set buttons go newest first and the undated ones last', async () => {
    const base = SETS[0]!;
    server.use(
      http.get(`${API}/auth/session`, () => adminSession()),
      http.get(`${API}/admin/overview`, () => ok(OVERVIEW)),
      http.get(`${API}/admin/sets`, () =>
        ok([
          { ...base, id: 'NOD', release_date: null },
          { ...base, id: 'OGN', release_date: '2025-10-31' },
          { ...base, id: 'VEN', release_date: '2026-08-01' },
        ]),
      ),
      http.get(`${API}/admin/jobs`, () => ok({ items: [] })),
    );
    await renderApp({ path: '/admin/riot', width: 1280 });
    await screen.findByRole('checkbox', { name: 'VEN' }, { timeout: 10000 });
    const group = screen.getByRole('group', { name: 'Sets to sync' });
    expect(
      within(group)
        .getAllByRole('checkbox')
        .map((box) => box.getAttribute('aria-label') ?? box.closest('label')?.textContent),
    ).toEqual(['VEN', 'OGN', 'NOD']);
  });
});
