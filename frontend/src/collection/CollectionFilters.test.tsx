import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { CollectionParams, GameMeta, StorageLocation } from '@/api/types';
import { renderWithI18n } from '@/test/i18n';
import { CollectionFilters } from './CollectionFilters';

/** `GET /meta/game` lists base values only (owner feedback S18 g). */
const META: GameMeta = {
  modes: ['1v1', '2v2'],
  domains: ['Fury', 'Calm', 'Mind', 'Body', 'Chaos', 'Order', 'Colorless'],
  types: ['Legend', 'Unit', 'Spell', 'Gear', 'Rune', 'Battlefield'],
  supertypes: ['Champion', 'Signature', 'Token', 'Basic'],
  rarities: ['Common', 'Uncommon', 'Rare', 'Epic', 'Showcase'],
  sets: [{ id: 'OGN', name: 'Origins', released_on: '2024-01-15', card_count: 6 }],
  price: { provider: 'cardmarket', currency: 'EUR', updated_on: null },
  rules: {},
  conditions: ['MT', 'NM'],
  languages: ['English'],
};

const GROUPS = [
  'Set',
  'Domain',
  'Type',
  'Rarity',
  'Foil',
  'On sale',
  'Condition',
  'Language',
  'With purchase price',
];

const GROUP_IDS = [
  'set',
  'domain',
  'type',
  'rarity',
  'foil',
  'selling',
  'condition',
  'language',
  'location',
  'has_purchase',
];

/** The groups start collapsed (feedback 2026-12-10 S12): a stored choice opens them all. */
function openAllGroups() {
  window.localStorage.setItem('rb_collection_facets', JSON.stringify(GROUP_IDS));
}

function renderFilters({
  meta = META,
  variant = 'sidebar',
  params = {},
  locations,
}: {
  meta?: GameMeta;
  variant?: 'sidebar' | 'sheet';
  params?: CollectionParams;
  locations?: StorageLocation[];
} = {}) {
  return renderWithI18n(
    <CollectionFilters
      variant={variant}
      params={params}
      setParams={() => undefined}
      meta={meta}
      facets={{}}
      total={0}
      onClear={() => undefined}
      locations={locations}
      onClose={() => undefined}
    />,
  );
}

const renderSidebar = (meta: GameMeta = META) => {
  openAllGroups();
  return renderFilters({ meta });
};

const toggle = (name: string) => screen.getByRole('button', { name });

describe('CollectionFilters (owner feedback S18 g)', () => {
  it('shows each facet group heading once', async () => {
    await renderSidebar();
    for (const title of ['Set', 'Domain', 'Type', 'Rarity', 'Condition', 'Language']) {
      // the group heading; the chip group keeps its legend for assistive technology only
      const shown = screen
        .getAllByText(title, { exact: true })
        .filter((element) => !element.closest('.sr-only'));
      expect(shown, title).toHaveLength(1);
      expect(shown[0]!.closest('button'), title).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('group', { name: title })).toBeInTheDocument();
    }
  });

  // The group heading names the tri-state (one visible heading per group, as on Cards).
  it('shows what every tri-state filter filters (owner feedback S24)', async () => {
    await renderSidebar();
    for (const [name, option] of [
      ['Foil', 'Foil only'],
      ['On sale', 'Any'],
      ['With purchase price', 'Any'],
    ]) {
      const group = screen.getByRole('radiogroup', { name });
      const label = document.getElementById(group.getAttribute('aria-labelledby')!);
      expect(label, name).toHaveTextContent(name);
      expect(label, name).toBeVisible();
      expect(label!.closest('.sr-only'), name).toBeNull();
      expect(within(group).getByRole('radio', { name: option })).toBeInTheDocument();
    }
  });

  it('translates every base type and domain', async () => {
    await renderSidebar();
    const types = screen.getByRole('group', { name: 'Type' });
    for (const name of ['Legend', 'Unit', 'Spell', 'Gear', 'Rune', 'Battlefield']) {
      expect(within(types).getByRole('button', { name })).toBeInTheDocument();
    }
    const domains = screen.getByRole('group', { name: 'Domain' });
    for (const name of ['Fury', 'Calm', 'Mind', 'Body', 'Chaos', 'Order', 'Colorless']) {
      expect(within(domains).getByRole('button', { name })).toBeInTheDocument();
    }
  });
});

describe('CollectionFilters set order (owner feedback S19)', () => {
  it('lists the set chips newest first and the sets without a date last', async () => {
    await renderSidebar({
      ...META,
      sets: [
        { id: 'OLD', name: 'Old', released_on: '2024-01-15', card_count: 1 },
        { id: 'NOD', name: 'No date', released_on: null, card_count: 1 },
        { id: 'NEW', name: 'New', released_on: '2026-09-01', card_count: 1 },
        { id: 'MID', name: 'Mid', released_on: '2025-06-01', card_count: 1 },
      ],
    });
    const sets = screen.getByRole('group', { name: 'Set' });
    expect(
      within(sets)
        .getAllByRole('button')
        .map((chip) => chip.textContent),
    ).toEqual(['NEW', 'MID', 'OLD', 'NOD']);
  });
});

describe('CollectionFilters groups like the Cards filters (feedback 2026-12-10 S12)', () => {
  for (const variant of ['sidebar', 'sheet'] as const) {
    it(`starts with every ${variant} group collapsed`, async () => {
      await renderFilters({ variant });
      for (const name of GROUPS) {
        expect(toggle(name), name).toHaveAttribute('aria-expanded', 'false');
        expect(toggle(name), name).toHaveAttribute('aria-controls');
      }
      expect(screen.queryByRole('group')).toBeNull();
      expect(screen.queryByRole('radiogroup')).toBeNull();
      // the footer stays outside the groups
      expect(screen.getByRole('button', { name: 'Clear filters' })).toBeInTheDocument();
    });
  }

  it('opens and closes a group and remembers the open groups in rb_collection_facets', async () => {
    await renderFilters();
    await userEvent.click(toggle('Condition'));
    await waitFor(() => expect(toggle('Condition')).toHaveAttribute('aria-expanded', 'true'));
    const content = document.getElementById(toggle('Condition').getAttribute('aria-controls')!);
    expect(content).toContainElement(screen.getByRole('group', { name: 'Condition' }));
    expect(JSON.parse(window.localStorage.getItem('rb_collection_facets')!)).toEqual(['condition']);
    await userEvent.click(toggle('Foil'));
    expect(JSON.parse(window.localStorage.getItem('rb_collection_facets')!)).toEqual([
      'condition',
      'foil',
    ]);
    await userEvent.click(toggle('Condition'));
    await waitFor(() => expect(toggle('Condition')).toHaveAttribute('aria-expanded', 'false'));
    expect(screen.queryByRole('group', { name: 'Condition' })).toBeNull();
    expect(JSON.parse(window.localStorage.getItem('rb_collection_facets')!)).toEqual(['foil']);
  });

  it('the sheet shares the stored open groups', async () => {
    window.localStorage.setItem('rb_collection_facets', JSON.stringify(['rarity', 'selling']));
    await renderFilters({ variant: 'sheet' });
    expect(toggle('Rarity')).toHaveAttribute('aria-expanded', 'true');
    expect(toggle('On sale')).toHaveAttribute('aria-expanded', 'true');
    expect(toggle('Set')).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByRole('group', { name: 'Rarity' })).toBeInTheDocument();
    expect(screen.getByRole('radiogroup', { name: 'On sale' })).toBeInTheDocument();
  });

  it('treats an invalid rb_collection_facets as all collapsed', async () => {
    for (const stored of ['not-json', '{"set":true}', '"set"']) {
      window.localStorage.setItem('rb_collection_facets', stored);
      const { unmount } = await renderFilters();
      for (const name of GROUPS)
        expect(toggle(name), stored).toHaveAttribute('aria-expanded', 'false');
      unmount();
    }
  });

  it('marks a collapsed group that is filtering with its number of active filters', async () => {
    await renderFilters({
      params: { condition: ['MT', 'NM'], foil: 'foil', location: ['DECK-001'] },
      locations: [
        {
          id: 1,
          code: 'DECK-001',
          description: null,
          position: 1,
          locked: false,
          is_default: false,
          deck_id: null,
          copies: 0,
          cards: 0,
        } as StorageLocation,
      ],
    });
    const condition = screen.getByRole('button', { name: /^Condition/ });
    expect(condition).toHaveAttribute('aria-expanded', 'false');
    expect(condition).toHaveAccessibleName('Condition (2 active filters)');
    expect(within(condition).getByText('2')).toBeVisible();
    expect(screen.getByRole('button', { name: /^Foil/ })).toHaveAccessibleName(
      'Foil (1 active filter)',
    );
    expect(screen.getByRole('button', { name: /^Location/ })).toHaveAccessibleName(
      'Location (1 active filter)',
    );
    // a group that is not filtering has no mark
    expect(toggle('Set')).toHaveAccessibleName('Set');
    expect(toggle('On sale')).toHaveAccessibleName('On sale');
  });
});
