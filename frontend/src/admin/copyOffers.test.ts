import { describe, expect, it } from 'vitest';
import type { AdminCard, AdminCardCopy } from '@/api/endpoints';
import { changedFields, copiesOutcome, copyOffers, isCopySet, sameValue } from './copyOffers';

const BASE: AdminCard = {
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
  image: 'rad_41.png',
  image_url: null,
  image_src: null,
  has_image: true,
};

const copy = (overrides: Partial<AdminCardCopy> = {}): AdminCardCopy => ({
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

describe('isCopySet (F13-i G5: promo sets and PLAT, as card_sanity.is_copy)', () => {
  it.each([
    ['RADX', true],
    ['OGSX', true],
    ['PLAT', true],
    ['RAD', false],
    ['X', false],
    ['OGN', false],
  ])('%s -> %s', (set, expected) => expect(isCopySet(set)).toBe(expected));
});

describe('sameValue (the server comparison: numbers as numbers, null = empty)', () => {
  it('null and empty text are the same', () => {
    expect(sameValue('tags', null, '')).toBe(true);
    expect(sameValue('might', null, null)).toBe(true);
  });
  it('numbers compare as numbers, a number never equals empty', () => {
    expect(sameValue('energy', 2, '2')).toBe(true);
    expect(sameValue('energy', 2, '02')).toBe(true);
    expect(sameValue('energy', 0, null)).toBe(false);
  });
  it('text compares exactly', () => {
    expect(sameValue('type', 'Spell', 'spell')).toBe(false);
    expect(sameValue('rarity', '02', '2')).toBe(false);
  });
});

describe('changedFields (what a PATCH changed of the synced fields)', () => {
  it('lists every changed synced field with the old and new value, in the form order', () => {
    const after = { ...BASE, domain: 'Fury', type: 'Unit', might: 3, image_url: 'https://x' };
    expect(changedFields(BASE, after)).toEqual([
      { field: 'domain', old: 'Chaos', new: 'Fury' },
      { field: 'type', old: 'Spell', new: 'Unit' },
      { field: 'might', old: null, new: 3 },
    ]);
  });
  it('nothing when only the image changed', () => {
    expect(changedFields(BASE, { ...BASE, image_url: 'https://x', image: 'b.webp' })).toEqual([]);
  });
});

describe('copyOffers (the copies that still hold the old value)', () => {
  const changes = changedFields(BASE, { ...BASE, type: 'Unit', energy: 3 });

  it('keeps each copy with the changes whose value equals the old one', () => {
    const offers = copyOffers(changes, [
      copy(),
      copy({ set_id: 'PLAT', card_id: 'rad41', energy: 5 }),
      copy({ set_id: 'RADX', card_id: '42', type: 'Gear', energy: 9 }),
    ]);
    expect(offers.map((offer) => [offer.copy.set_id, offer.copy.card_id])).toEqual([
      ['RADX', '41'],
      ['PLAT', 'rad41'],
    ]);
    expect(offers[0]!.changes.map((change) => change.field)).toEqual(['type', 'energy']);
    expect(offers[1]!.changes.map((change) => change.field)).toEqual(['type']);
  });

  it('no offer without a matching copy', () => {
    expect(copyOffers(changes, [copy({ type: 'Gear', energy: 9 })])).toEqual([]);
    expect(copyOffers(changes, [])).toEqual([]);
  });
});

describe('copiesOutcome (the toast counts)', () => {
  it('counts updated copies and only the offered values skipped', () => {
    const changes = changedFields(BASE, { ...BASE, type: 'Unit', energy: 3 });
    const offers = copyOffers(changes, [
      copy(),
      copy({ set_id: 'PLAT', card_id: 'rad41', energy: 5 }),
    ]);
    expect(
      copiesOutcome(offers, {
        applied: [
          { set_id: 'RADX', card_id: '41', field: 'type' },
          { set_id: 'RADX', card_id: '41', field: 'energy' },
        ],
        // PLAT's energy was never offered: not a "changed meanwhile"
        skipped: [{ set_id: 'PLAT', card_id: 'rad41', field: 'energy', reason: 'changed' }],
      }),
    ).toEqual({ updated: 1, skipped: 0 });
    expect(
      copiesOutcome(offers, {
        applied: [],
        skipped: [{ set_id: 'PLAT', card_id: 'rad41', field: 'type', reason: 'changed' }],
      }),
    ).toEqual({ updated: 0, skipped: 1 });
  });
});
