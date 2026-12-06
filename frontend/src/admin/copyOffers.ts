import type { AdminCard, AdminCardCopiesResult, AdminCardCopy } from '@/api/endpoints';

/**
 * F13-i G5: after a fix of a base card, the copies (promo `<set>X`, plated `PLAT`) that still
 * hold the old value are offered the same fix. Pure helpers; the server decides again on apply.
 */

/** The synced fields the card editor changes that a copy can receive (never the image). */
export const COPY_FIELDS = [
  'name',
  'domain',
  'type',
  'tags',
  'energy',
  'power',
  'might',
  'ability',
  'rarity',
  'artist',
] as const;
export type CopyField = (typeof COPY_FIELDS)[number];

const NUMBER_FIELDS: ReadonlySet<CopyField> = new Set(['energy', 'power', 'might']);

export type CopyChange = { field: CopyField; old: string | number | null; new: string | number };
export type CopyOffer = { copy: AdminCardCopy; changes: CopyChange[] };

type Value = string | number | null | undefined;

/** A promo set (`RADX`) or PLAT: its cards are copies (`card_sanity.is_copy`). */
export function isCopySet(setId: string): boolean {
  return setId === 'PLAT' || (setId.length > 1 && setId.endsWith('X'));
}

/** The server comparison (`change_review.matches`): numbers as numbers, null = empty text. */
export function sameValue(field: CopyField, a: Value, b: Value): boolean {
  const left = a === null || a === undefined ? '' : String(a);
  const right = b === null || b === undefined ? '' : String(b);
  if (NUMBER_FIELDS.has(field) && left !== '' && right !== '') {
    return Number.parseInt(left, 10) === Number.parseInt(right, 10);
  }
  return left === right;
}

/** The synced fields a PATCH changed, in the form order (a PATCH never clears a field). */
export function changedFields(before: AdminCard, after: AdminCard): CopyChange[] {
  const changes: CopyChange[] = [];
  for (const field of COPY_FIELDS) {
    const next = after[field];
    if (next === null || next === undefined) continue;
    if (!sameValue(field, before[field], next)) {
      changes.push({ field, old: before[field] ?? null, new: next });
    }
  }
  return changes;
}

/** The copies with at least one change whose current value is the old one. */
export function copyOffers(
  changes: readonly CopyChange[],
  copies: readonly AdminCardCopy[],
): CopyOffer[] {
  return copies
    .map((copy) => ({
      copy,
      changes: changes.filter((change) => sameValue(change.field, copy[change.field], change.old)),
    }))
    .filter((offer) => offer.changes.length > 0);
}

export const copyKey = (copy: { set_id: string; card_id: string }) =>
  `${copy.set_id}-${copy.card_id}`;

/**
 * The toast counts of an apply: the copies updated, and the offered copies the server skipped
 * because their value changed meanwhile (a skip of a change the copy was not offered is not one).
 */
export function copiesOutcome(offers: readonly CopyOffer[], result: AdminCardCopiesResult) {
  const offered = new Set(
    offers.flatMap((offer) =>
      offer.changes.map((change) => `${copyKey(offer.copy)}|${change.field}`),
    ),
  );
  const skipped = result.skipped.filter((one) => offered.has(`${copyKey(one)}|${one.field}`));
  return {
    updated: new Set(result.applied.map(copyKey)).size,
    skipped: new Set(skipped.map(copyKey)).size,
  };
}
