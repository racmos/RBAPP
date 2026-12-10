/**
 * The choices of the add to collection dialog (F3-g S7, owner feedback S9, rewritten for the
 * dialog of feedback 2026-12-10 S11): condition and language are required, NM and English by
 * default; the session list with Undo stays.
 */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { clearToasts } from '@/components/ui/toastStore';
import { openAddDialog } from '@/test/addDialog';
import { aylaLines, withCard } from '@/test/fixtures/collection';
import { foilCommon } from '@/test/fixtures/cards';
import { withLocations } from '@/test/locations';
import { API, failure, ok } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { QUICK_ADD_KEY } from './quickAdd';

type Sent = { method: string; path: string; body: Record<string, unknown> | null };
const sent: Sent[] = [];
const posts = () =>
  sent.filter((r) => r.method === 'POST' && r.path === `${API}/collection`).map((r) => r.body);
beforeEach(() => {
  clearToasts();
  sent.length = 0;
  withLocations();
  server.events.on('request:start', async ({ request }) => {
    const url = new URL(request.url);
    if (!url.pathname.startsWith(`${API}/collection`)) return;
    const body =
      request.method === 'GET' || request.method === 'DELETE'
        ? null
        : ((await request.clone().json()) as Record<string, unknown>);
    sent.push({ method: request.method, path: url.pathname, body });
  });
});
afterEach(() => server.events.removeAllListeners());

const foilSwitch = () => screen.getByRole('switch', { name: 'Foil' });
const addButton = () => screen.getByRole('button', { name: 'Add' });
const condition = () => screen.getByRole('combobox', { name: 'Condition' });
const language = () => screen.getByRole('combobox', { name: 'Language' });

/** Chooses a card by its tile, once the default location is there. */
async function choose(name: RegExp) {
  const list = await screen.findByRole('list', { name: 'Results' });
  await userEvent.click(within(list).getByRole('button', { name }));
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'Location' })).toHaveValue('11'));
}

describe('Add to collection choices (F3-g S7, feedback 2026-12-10 S11)', () => {
  it('cannot add until a card is chosen', async () => {
    await openAddDialog();
    expect(screen.getByRole('dialog', { name: 'Add to collection' })).toBeVisible();
    expect(addButton()).toBeDisabled();
    expect(screen.getByText('Choose a card first.')).toBeVisible();
  });

  it('asks for condition and language, Near Mint and English by default, never "Not set"', async () => {
    await openAddDialog();
    expect(condition()).toHaveValue('NM');
    expect(condition()).toBeRequired();
    expect(language()).toHaveValue('English');
    expect(language()).toBeRequired();
    expect(within(condition()).queryByRole('option', { name: 'Not set' })).toBeNull();
    expect(within(language()).queryByRole('option', { name: 'Not set' })).toBeNull();
  });

  it('always sends a condition and a language', async () => {
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ condition: 'NM', language: 'English' });
  });

  it('adds a foil copy with the typed values and stays open for the next card', async () => {
    await openAddDialog();
    await choose(/Ember Wisp/);
    expect(foilSwitch()).toBeEnabled();
    await userEvent.click(foilSwitch());
    await userEvent.click(screen.getByRole('button', { name: 'More copies: Copies' }));
    await userEvent.selectOptions(condition(), 'Excellent (EX)');
    await userEvent.click(screen.getByRole('switch', { name: 'On sale' }));
    await userEvent.click(addButton());

    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({
      set_id: 'OGN',
      card_id: '12',
      foil: true,
      qty: 2,
      condition: 'EX',
      language: 'English',
      selling: true,
    });
    expect(await screen.findByText('Added to your collection in B001-F001-P0001.')).toBeVisible();
    // the dialog is still there, ready for the next card
    expect(screen.getByRole('dialog', { name: 'Add to collection' })).toBeVisible();
    expect(screen.getByText('Choose a card first.')).toBeVisible();
    expect(addButton()).toBeDisabled();
  });

  it('says so when the copies were added to an existing line', async () => {
    server.use(
      http.post(`${API}/collection`, () =>
        ok({ line: { ...withCard(aylaLines[0]) }, merged: true }, 201),
      ),
    );
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    expect(
      await screen.findByText('Added to a line you already had, in B001-F001-P0001.'),
    ).toBeVisible();
  });

  it('shows the server error translated and keeps the card chosen', async () => {
    server.use(
      http.post(`${API}/collection`, () =>
        failure(400, { error: 'Bad Request', message: 'x', code: 'foil_not_allowed' }),
      ),
    );
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    expect(await screen.findByText('This card has no foil version.')).toBeVisible();
    expect(screen.getByText('Chosen card: Ember Wisp')).toBeVisible();
    expect(addButton()).toBeEnabled();
  });

  it('disables everything offline and says why', async () => {
    await openAddDialog({ offline: true });
    expect(screen.getByText('You need a connection to make changes.')).toBeVisible();
    expect(condition()).toBeDisabled();
    expect(foilSwitch()).toBeDisabled();
    expect(addButton()).toBeDisabled();
  });

  it('keeps foil, quantity, condition and language for the next card', async () => {
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(foilSwitch());
    await userEvent.click(screen.getByRole('button', { name: 'More copies: Copies' }));
    await userEvent.selectOptions(condition(), 'Excellent (EX)');
    await userEvent.selectOptions(language(), 'French');
    await userEvent.click(addButton());
    await screen.findByText('Added to your collection in B001-F001-P0001.');

    expect(foilSwitch()).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('spinbutton', { name: 'Copies' })).toHaveValue(2);
    expect(condition()).toHaveValue('EX');
    expect(language()).toHaveValue('French');
  });

  it('remembers the choices for the session and restores them when it opens again', async () => {
    const first = await openAddDialog();
    await userEvent.click(foilSwitch());
    await userEvent.selectOptions(condition(), 'Excellent (EX)');
    await userEvent.selectOptions(language(), 'Spanish');
    await waitFor(() =>
      expect(JSON.parse(sessionStorage.getItem(QUICK_ADD_KEY) ?? '{}')).toMatchObject({
        foil: true,
        qty: 1,
        condition: 'EX',
        language: 'Spanish',
      }),
    );
    expect(localStorage.getItem(QUICK_ADD_KEY)).toBeNull();
    first.unmount();

    await openAddDialog();
    expect(foilSwitch()).toHaveAttribute('aria-checked', 'true');
    expect(condition()).toHaveValue('EX');
    expect(language()).toHaveValue('Spanish');
  });

  it('ignores a stored value it cannot read', async () => {
    sessionStorage.setItem(QUICK_ADD_KEY, '{"set": 3, "qty": -4, "foil": "yes"');
    await openAddDialog();
    expect(screen.getByRole('spinbutton', { name: 'Copies' })).toHaveValue(1);
    expect(foilSwitch()).toHaveAttribute('aria-checked', 'false');
    expect(condition()).toHaveValue('NM');
    expect(language()).toHaveValue('English');
  });

  it('drops stored values that are out of range, keeping the rest', async () => {
    sessionStorage.setItem(
      QUICK_ADD_KEY,
      JSON.stringify({ qty: 0, foil: true, condition: 7, language: 'Spanish' }),
    );
    await openAddDialog();
    expect(screen.getByRole('spinbutton', { name: 'Copies' })).toHaveValue(1);
    expect(foilSwitch()).toHaveAttribute('aria-checked', 'true');
    expect(condition()).toHaveValue('NM');
    expect(language()).toHaveValue('Spanish');
  });

  it('does not post a foil copy of a card without a foil version, and stays usable', async () => {
    await openAddDialog();
    await userEvent.click(foilSwitch());
    await choose(/Fury Rune/);
    expect(screen.getByText('Chosen card: Fury Rune')).toBeVisible();
    expect(screen.getByText('This card has no foil version.')).toBeVisible();
    await userEvent.click(addButton());
    // the hint under the switch and the refusal of the add, both in English
    await waitFor(() =>
      expect(screen.getAllByText('This card has no foil version.')).toHaveLength(2),
    );
    expect(posts()).toHaveLength(0);

    // turning foil off adds it
    await userEvent.click(foilSwitch());
    await userEvent.click(addButton());
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0]).toMatchObject({ card_id: 'r01', foil: false });
  });
});

describe('Add to collection session list (owner feedback S9)', () => {
  it('lists the cards added in this session, newest first', async () => {
    let id = 9000;
    server.use(
      http.post(`${API}/collection`, async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        id += 1;
        return ok({ line: { ...withCard(aylaLines[0]), ...body, id }, merged: false }, 201);
      }),
    );
    await openAddDialog();
    expect(screen.queryByRole('list', { name: 'Added in this session' })).toBeNull();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    await screen.findByText('Added to your collection in B001-F001-P0001.');
    await choose(/Ayla/);
    await userEvent.click(screen.getByRole('button', { name: 'More copies: Copies' }));
    await userEvent.click(addButton());

    const session = await screen.findByRole('list', { name: 'Added in this session' });
    await waitFor(() => expect(within(session).getAllByRole('listitem')).toHaveLength(2));
    const [newest, oldest] = within(session).getAllByRole('listitem');
    expect(newest).toHaveTextContent("Ayla, Fury's Champion");
    expect(newest).toHaveTextContent('OGN #79');
    expect(newest).toHaveTextContent('2 copies');
    expect(oldest).toHaveTextContent('Ember Wisp');
    expect(oldest).toHaveTextContent('1 copy');
  });

  it('undoes a new line with DELETE and offers to put it back', async () => {
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    await userEvent.click(await screen.findByRole('button', { name: 'Undo: Ember Wisp' }));

    await waitFor(() =>
      expect(sent.some((r) => r.method === 'DELETE' && r.path === `${API}/collection/9001`)).toBe(
        true,
      ),
    );
    expect(await screen.findByText('Entry undone.')).toBeVisible();
    expect(screen.queryByRole('list', { name: 'Added in this session' })).toBeNull();

    // the toast puts the deleted line back
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(await screen.findByText('Line restored.')).toBeVisible();
  });

  it('undoes copies merged into an existing line by lowering its quantity', async () => {
    server.use(
      http.post(`${API}/collection`, async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        return ok(
          {
            line: {
              ...withCard(aylaLines[0], foilCommon),
              ...body,
              id: 1201,
              qty: 5,
              updated_at: '2026-10-29T10:00:00Z',
            },
            merged: true,
          },
          201,
        );
      }),
    );
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(screen.getByRole('button', { name: 'More copies: Copies' }));
    await userEvent.click(addButton());
    await userEvent.click(await screen.findByRole('button', { name: 'Undo: Ember Wisp' }));

    await waitFor(() => expect(sent.some((r) => r.method === 'PATCH')).toBe(true));
    const patch = sent.find((r) => r.method === 'PATCH')!;
    expect(patch.path).toBe(`${API}/collection/1201`);
    expect(patch.body).toEqual({ qty: 3, if_updated_at: '2026-10-29T10:00:00Z' });
    expect(sent.some((r) => r.method === 'DELETE')).toBe(false);
    expect(await screen.findByText('Entry undone.')).toBeVisible();
  });

  it('sums repeated adds that merge into a line of this session into one row', async () => {
    let calls = 0;
    server.use(
      http.post(`${API}/collection`, async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        calls += 1;
        return ok(
          {
            line: { ...withCard(aylaLines[0], foilCommon), ...body, id: 9001, qty: calls },
            merged: calls > 1,
          },
          201,
        );
      }),
    );
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    await screen.findByText('Added to your collection in B001-F001-P0001.');
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    await screen.findByText('Added to a line you already had, in B001-F001-P0001.');

    const session = screen.getByRole('list', { name: 'Added in this session' });
    await waitFor(() =>
      expect(within(session).getByRole('listitem')).toHaveTextContent('2 copies'),
    );
    // the line was created in this session, so undo deletes it
    await userEvent.click(screen.getByRole('button', { name: 'Undo: Ember Wisp' }));
    await waitFor(() =>
      expect(sent.some((r) => r.method === 'DELETE' && r.path === `${API}/collection/9001`)).toBe(
        true,
      ),
    );
  });

  it('keeps the row and says why when the undo fails', async () => {
    server.use(
      http.delete(`${API}/collection/:id`, () =>
        failure(409, { error: 'Conflict', message: 'x', code: 'stale_line' }),
      ),
    );
    await openAddDialog();
    await choose(/Ember Wisp/);
    await userEvent.click(addButton());
    await userEvent.click(await screen.findByRole('button', { name: 'Undo: Ember Wisp' }));
    expect(
      await screen.findByText('This line changed in another window. Reload and try again.'),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Undo: Ember Wisp' })).toBeVisible();
  });
});
