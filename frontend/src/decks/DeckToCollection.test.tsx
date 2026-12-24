/**
 * "Add deck to collection" (owner request 2026-12-24, S1-S5): from the deck's Collection tab, a
 * dialog with one checkbox per zone, the copies of the marked zones with a printing and (for
 * commons and uncommons) a foil switch per copy, condition and language (NM / English), the
 * location (the default one, editable) and one POST of every chosen copy.
 */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { axe } from 'vitest-axe';
import type { DeckToCollectionCopy, DeckVsCollection } from '@/api/types';
import { clearToasts } from '@/components/ui/toastStore';
import { withDecks, withToCollection, withVsCollection } from '@/test/decks';
import { deckDetails, listItemOf, rivenToCollection } from '@/test/fixtures/decks';
import { binder, lockedBox } from '@/test/fixtures/locations';
import { withLocations } from '@/test/locations';
import { failure } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { SRC_DIR, declsFor, readCss } from '@/test/css';
import { renderApp } from '@/test/renderApp';
import { findToast, installWishlists, signedIn } from '@/test/wishlists';

const LONG = { timeout: 10000 };
const PHONE = 390;
const VS: DeckVsCollection = {
  missing: [],
  complete: 24,
  names: 24,
  cost_eur: 0,
  owned_value: 39.15,
  unpriced: 0,
};

afterEach(() => {
  vi.restoreAllMocks();
  server.events.removeAllListeners();
  clearToasts();
});

async function openDialog(width = PHONE) {
  signedIn();
  withDecks(deckDetails.map(listItemOf), deckDetails);
  installWishlists();
  const vs = withVsCollection(() => VS);
  const app = await renderApp({ path: '/decks/41', width });
  await screen.findByRole('heading', { level: 1 }, LONG);
  await userEvent.click(screen.getByRole('tab', { name: 'Collection' }));
  const panel = screen.getByRole('tabpanel', { name: 'Collection' });
  await within(panel).findByText('Cards missing', {}, LONG);
  const button = within(panel).getByRole('button', { name: 'Add deck to collection' });
  await waitFor(() => expect(button).toBeEnabled());
  await userEvent.click(button);
  const dialog = await screen.findByRole('dialog', { name: 'Add deck to collection' });
  await within(dialog).findByRole('checkbox', { name: 'Legend (1)' }, LONG);
  return { ...app, dialog, vs };
}

const zone = (dialog: HTMLElement, name: RegExp | string) =>
  within(dialog).getByRole('checkbox', { name });
const addButton = (dialog: HTMLElement) => within(dialog).getByRole('button', { name: 'Add' });
const group = (dialog: HTMLElement, name: string) => within(dialog).getByRole('group', { name });
const sorted = (copies: DeckToCollectionCopy[]) =>
  [...copies].sort((a, b) =>
    `${a.set}-${a.id}-${a.foil}`.localeCompare(`${b.set}-${b.id}-${b.foil}`),
  );

describe('Add deck to collection', () => {
  it('lists one checkbox per zone with its copies, every zone with cards marked', async () => {
    withLocations([binder, lockedBox]);
    withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    const boxes = within(within(dialog).getByRole('group', { name: 'Zones' })).getAllByRole(
      'checkbox',
    );
    expect(
      boxes.map((box) => box.getAttribute('aria-label') ?? box.closest('label')?.textContent),
    ).toEqual([
      'Legend (1)',
      'Champion (1)',
      'Main deck (39)',
      'Battlefields (3)',
      'Runes (12)',
      'Sideboard (0)',
    ]);
    expect(boxes.slice(0, 5).every((box) => (box as HTMLInputElement).checked)).toBe(true);
    expect(zone(dialog, 'Sideboard (0)')).toBeDisabled();
    expect(zone(dialog, 'Sideboard (0)')).not.toBeChecked();
    expect(within(dialog).getByText('56 copies from 5 zones')).toBeVisible();
    expect(within(dialog).getByRole('heading', { name: 'Main deck' })).toBeVisible();
    expect(group(dialog, 'Discipline, 3 copies')).toBeVisible();
  }, 30000);

  it('opens on NM, English and the default location, and sends them with every copy', async () => {
    withLocations([binder, lockedBox]);
    const calls = withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    expect(within(dialog).getByRole('combobox', { name: 'Condition' })).toHaveValue('NM');
    expect(within(dialog).getByRole('combobox', { name: 'Language' })).toHaveValue('English');
    await waitFor(() =>
      expect(within(dialog).getByRole('combobox', { name: 'Location' })).toHaveValue('11'),
    );
    await userEvent.click(addButton(dialog));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    const body = calls.posts[0];
    expect(body.condition).toBe('NM');
    expect(body.language).toBe('English');
    expect(body.location_id).toBe(11);
    expect(body.copies.reduce((sum, copy) => sum + copy.qty, 0)).toBe(56);
    expect(body.copies.every((copy) => copy.foil === false)).toBe(true);
    expect(body.copies).toContainEqual({ set: 'OGN', id: '310', foil: false, qty: 3 });
    expect(body.copies).toContainEqual({ set: 'OGN', id: 'r05', foil: false, qty: 7 });
    expect(body.copies).toHaveLength(20);
  }, 30000);

  it('unticking a zone takes its lines out of the dialog and of the request', async () => {
    withLocations([binder]);
    const calls = withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    await userEvent.click(zone(dialog, 'Main deck (39)'));
    await userEvent.click(zone(dialog, 'Runes (12)'));
    expect(within(dialog).queryByRole('heading', { name: 'Main deck' })).toBeNull();
    expect(within(dialog).queryByRole('group', { name: 'Discipline, 3 copies' })).toBeNull();
    expect(within(dialog).getByText('5 copies from 3 zones')).toBeVisible();
    await userEvent.click(addButton(dialog));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    expect(sorted(calls.posts[0].copies)).toEqual([
      { set: 'OGN', id: '300', foil: false, qty: 1 },
      { set: 'OGN', id: '301', foil: false, qty: 1 },
      { set: 'OGN', id: '330', foil: false, qty: 1 },
      { set: 'OGN', id: '331', foil: false, qty: 1 },
      { set: 'OGN', id: '332', foil: false, qty: 1 },
    ]);
  }, 30000);

  it('every copy can take another printing and foil, sent as separate copies', async () => {
    withLocations([binder]);
    const calls = withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    for (const name of ['Legend (1)', 'Champion (1)', 'Battlefields (3)', 'Runes (12)'])
      await userEvent.click(zone(dialog, name));
    const discipline = group(dialog, 'Discipline, 3 copies');
    expect(
      within(discipline)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['OGN · #310 · Common', 'OGS · #7 · Rare', 'OGN · #310a · Showcase']);
    await userEvent.click(within(discipline).getByRole('button', { name: 'Choose per copy' }));
    const first = group(dialog, 'Discipline, copy 1');
    const second = group(dialog, 'Discipline, copy 2');
    expect(within(first).getByRole('switch', { name: 'Foil' })).not.toBeChecked();
    await userEvent.selectOptions(within(first).getByRole('combobox', { name: 'Printing' }), [
      'OGS · #7 · Rare',
    ]);
    // A rare has no foil version: the switch goes away.
    expect(within(first).queryByRole('switch', { name: 'Foil' })).toBeNull();
    expect(within(first).getByText('No foil version')).toBeVisible();
    await userEvent.click(within(second).getByRole('switch', { name: 'Foil' }));
    expect(within(second).getByRole('switch', { name: 'Foil' })).toBeChecked();
    await userEvent.click(addButton(dialog));
    await waitFor(() => expect(calls.posts).toHaveLength(1));
    const copies = calls.posts[0].copies.filter((copy) => copy.id === '310' || copy.id === '7');
    expect(sorted(copies)).toEqual([
      { set: 'OGN', id: '310', foil: false, qty: 1 },
      { set: 'OGN', id: '310', foil: true, qty: 1 },
      { set: 'OGS', id: '7', foil: false, qty: 1 },
    ]);
  }, 30000);

  it('offers the foil switch only for commons and uncommons, never runes', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    expect(within(group(dialog, 'The Exile, 1 copy')).queryByRole('switch')).toBeNull();
    expect(within(group(dialog, 'Chaos Rune, 7 copies')).queryByRole('switch')).toBeNull();
    expect(
      within(group(dialog, 'Discipline, 3 copies')).getByRole('switch', { name: 'Foil' }),
    ).toBeVisible();
  }, 30000);

  it('without a location it says so, links to create one and cannot add', async () => {
    withLocations([]);
    const calls = withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    expect(
      await within(dialog).findByText('You need a location before adding cards.', {}, LONG),
    ).toBeVisible();
    expect(within(dialog).getByRole('link', { name: 'Create a location' })).toHaveAttribute(
      'href',
      '/riftbound/app/locations',
    );
    expect(addButton(dialog)).toBeDisabled();
    expect(calls.posts).toHaveLength(0);
  }, 30000);

  it('on success it closes, toasts the result with "Open collection" and refreshes', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection);
    const { dialog, vs, router } = await openDialog();
    const reads = vs.reads;
    await userEvent.click(addButton(dialog));
    expect(await findToast('Added 56 copies (20 lines) to B001-F001-P0001.')).toBeVisible();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(vs.reads).toBeGreaterThan(reads));
    await userEvent.click(screen.getByRole('button', { name: 'Open collection' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/riftbound/app/collection'));
  }, 30000);

  it('keeps Cancel and Add at the top, with the summary, before the zones (owner 2026-12-24)', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection);
    const { dialog } = await openDialog();
    const add = addButton(dialog);
    const cancel = within(dialog).getByRole('button', { name: 'Cancel' });
    const zones = within(dialog).getByRole('group', { name: 'Zones' });
    const before = (a: Element, b: Element) =>
      Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(before(cancel, zones)).toBe(true);
    expect(before(add, zones)).toBe(true);
    // the summary sits in the same bar as the buttons
    const bar = add.closest('[data-testid="to-collection-bar"]');
    expect(bar).not.toBeNull();
    expect(within(bar as HTMLElement).getByText(/copies? from/)).toBeVisible();
    // and the bar stays in view while a long deck scrolls
    const css = readCss(join(SRC_DIR, 'decks/DeckToCollection.module.css'));
    expect(declsFor(css, '.topBar')).toEqual(
      expect.arrayContaining([
        { prop: 'position', value: 'sticky' },
        { prop: 'top', value: 'calc(-1 * var(--pad))' },
      ]),
    );
  }, 30000);

  it('shows an error next to Add, in the top bar', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection, () =>
      failure(400, {
        error: 'Bad Request',
        message: 'This card has no foil version.',
        code: 'foil_not_allowed',
      }),
    );
    const { dialog } = await openDialog();
    await userEvent.click(addButton(dialog));
    const alert = await within(dialog).findByRole('alert');
    expect(alert.closest('[data-testid="to-collection-bar"]')).not.toBeNull();
  }, 30000);

  it('an error stays in the dialog', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection, () =>
      failure(400, {
        error: 'Bad Request',
        message: 'This card has no foil version.',
        code: 'foil_not_allowed',
      }),
    );
    const { dialog } = await openDialog();
    await userEvent.click(addButton(dialog));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'This card has no foil version.',
    );
    expect(screen.getByRole('dialog', { name: 'Add deck to collection' })).toBeVisible();
  }, 30000);

  it('a locked location answer stays in the dialog', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection, () =>
      failure(409, {
        error: 'Conflict',
        message: 'Locked locations cannot change: B001-F001-P0001. Unlock them first.',
        code: 'location_locked',
      }),
    );
    const { dialog } = await openDialog();
    await userEvent.click(addButton(dialog));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'This location is locked. Unlock it first.',
    );
  }, 30000);

  it('is axe clean on a phone', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection);
    const { dialog } = await openDialog(PHONE);
    expect(await axe(dialog)).toHaveNoViolations();
  }, 30000);

  it('is axe clean at 1280 px, the copies in a table', async () => {
    withLocations([binder]);
    withToCollection(rivenToCollection);
    const { dialog } = await openDialog(1280);
    expect(within(dialog).getAllByRole('table').length).toBeGreaterThan(0);
    expect(await axe(dialog)).toHaveNoViolations();
  }, 30000);
});
