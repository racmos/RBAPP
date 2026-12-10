/**
 * The location of the add to collection dialog (F16-R4a, rewritten for owner feedback
 * 2026-12-10 S11 and L2): required, the default one preselected every time it opens, another
 * one can be chosen and marked as the default; without a location nothing can be added.
 */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import type { StorageLocation } from '@/api/types';
import { clearToasts } from '@/components/ui/toastStore';
import { openAddDialog } from '@/test/addDialog';
import { binder, deckLocation, lockedBox } from '@/test/fixtures/locations';
import { recordRequests, withLocations, writes } from '@/test/locations';
import { API, failure } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { QUICK_ADD_KEY } from './quickAdd';

beforeEach(() => clearToasts());
afterEach(() => server.events.removeAllListeners());

/** A second free location, after the locked ones. */
const box: StorageLocation = {
  ...binder,
  id: 14,
  code: 'B002-F001-P0001',
  description: 'Blue box',
  position: 4,
  is_default: false,
};
const allLocations = [binder, lockedBox, deckLocation, box];

const locationSelect = () => screen.getByRole('combobox', { name: 'Location' });
const addButton = () => screen.getByRole('button', { name: 'Add' });
const markDefault = () => screen.queryByRole('button', { name: 'Mark as default' });

async function chooseEmber() {
  const list = await screen.findByRole('list', { name: 'Results' });
  await userEvent.click(within(list).getByRole('button', { name: /Ember Wisp/ }));
}

async function addEmber() {
  await chooseEmber();
  await userEvent.click(addButton());
}

describe('Add to collection location (S11, L2)', () => {
  it('is required and opens on the default location, locked ones listed but not offered', async () => {
    withLocations(allLocations);
    await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
    expect(locationSelect()).toBeRequired();
    const options = within(locationSelect()).getAllByRole('option');
    expect(options.map((option) => option.textContent)).toEqual([
      'B001-F001-P0001 — Red binder · Default',
      'B001-F001-P0002 · Locked',
      'DECK-001 — Ayla aggro · Locked',
      'B002-F001-P0001 — Blue box',
    ]);
    expect(options[0]).toBeEnabled();
    expect(options[1]).toBeDisabled();
    expect(options[2]).toBeDisabled();
    expect(options[3]).toBeEnabled();
    // the default one shows it, and has nothing to mark
    expect(screen.getByText('Default location')).toBeVisible();
    expect(markDefault()).toBeNull();
  });

  it('places every added card in the chosen location', async () => {
    withLocations(allLocations);
    const sent = recordRequests();
    await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
    await userEvent.selectOptions(locationSelect(), 'B002-F001-P0001 — Blue box');
    await addEmber();
    await waitFor(() => expect(writes(sent)).toHaveLength(2));
    expect(writes(sent)[0]).toMatchObject({ method: 'POST', path: '/collection' });
    // the new copies go from unassigned into the location; the line's other places stay
    expect(writes(sent)[1]).toMatchObject({
      method: 'POST',
      path: '/collection/9001/locations/move',
      body: { from_location_id: null, to_location_id: 14, qty: 1 },
    });
    expect(await screen.findByText('Added to your collection in B002-F001-P0001.')).toBeVisible();

    // the next card of the session goes to the same place
    await addEmber();
    await waitFor(() => expect(writes(sent)).toHaveLength(4));
    expect(writes(sent)[3]!.body).toEqual({ from_location_id: null, to_location_id: 14, qty: 1 });
  });

  it('opens on the default location again, whatever was chosen before', async () => {
    withLocations(allLocations);
    sessionStorage.setItem(QUICK_ADD_KEY, JSON.stringify({ qty: 2, location_id: 14 }));
    const view = await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
    await userEvent.selectOptions(locationSelect(), 'B002-F001-P0001 — Blue box');
    view.unmount();

    await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
  });

  it('"Mark as default" makes the chosen location the default for the next adds', async () => {
    withLocations(allLocations);
    const sent = recordRequests();
    const view = await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
    await userEvent.selectOptions(locationSelect(), 'B002-F001-P0001 — Blue box');
    await userEvent.click(markDefault()!);

    await waitFor(() =>
      expect(writes(sent)).toContainEqual(
        expect.objectContaining({ method: 'POST', path: '/locations/14/default' }),
      ),
    );
    expect(await screen.findByText('B002-F001-P0001 is now your default location.')).toBeVisible();
    await waitFor(() => expect(markDefault()).toBeNull());
    expect(screen.getByText('Default location')).toBeVisible();
    expect(
      within(locationSelect()).getByRole('option', {
        name: 'B002-F001-P0001 — Blue box · Default',
      }),
    ).toBeInTheDocument();

    // opened again, it starts on the new default
    view.unmount();
    await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('14'));
  });

  it('says so when marking the default fails, and keeps the old one', async () => {
    withLocations(allLocations);
    server.use(
      http.post(`${API}/locations/:id/default`, () =>
        failure(404, { error: 'Not Found', message: 'Not found' }),
      ),
    );
    await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
    await userEvent.selectOptions(locationSelect(), 'B002-F001-P0001 — Blue box');
    await userEvent.click(markDefault()!);
    expect(await screen.findByText(/The default location was not changed/)).toBeVisible();
    expect(markDefault()).toBeVisible();
  });

  it('without a location it cannot add and links to create one', async () => {
    withLocations([]);
    const onClose = () => closed.push(true);
    const closed: boolean[] = [];
    const { where } = await openAddDialog({ onClose });
    expect(await screen.findByText('You need a location before adding cards.')).toBeVisible();
    await chooseEmber();
    expect(addButton()).toBeDisabled();
    await userEvent.click(screen.getByRole('link', { name: 'Create a location' }));
    expect(where()).toBe('/locations');
    expect(closed).toEqual([true]);
  });

  it('cannot add when every location is locked', async () => {
    withLocations([lockedBox, deckLocation]);
    await openAddDialog();
    expect(
      await screen.findByText('Every location is locked. Unlock one to add cards.'),
    ).toBeVisible();
    await chooseEmber();
    expect(addButton()).toBeDisabled();
  });

  it('keeps the added card unassigned and says so when placing it fails', async () => {
    withLocations(allLocations);
    server.use(
      http.post(`${API}/collection/:id/locations/move`, () =>
        failure(409, { error: 'Conflict', code: 'location_locked' }),
      ),
    );
    const sent = recordRequests();
    await openAddDialog();
    await waitFor(() => expect(locationSelect()).toHaveValue('11'));
    await addEmber();
    expect(
      await screen.findByText(
        'The card was added but stays unassigned: This location is locked. Unlock it first.',
      ),
    ).toBeVisible();
    expect(writes(sent).filter((r) => r.method === 'DELETE')).toEqual([]);
    const session = screen.getByRole('list', { name: 'Added in this session' });
    expect(within(session).getByText('Ember Wisp')).toBeVisible();
  });
});
