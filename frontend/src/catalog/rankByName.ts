import type { CardSummary } from '@/api/types';

const fold = (value: string) =>
  value.normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase().trim();

/**
 * The search also matches ability text and tags, so a card can come first without its name
 * matching (owner feedback S18 d). Exact names first, then names that start with the query, then
 * names that contain it, then the rest; each group keeps the API order.
 */
export function rankByName(items: readonly CardSummary[], query: string): CardSummary[] {
  const needle = fold(query);
  if (!needle) return [...items];
  const rank = (card: CardSummary) => {
    const name = fold(card.name);
    if (name === needle) return 0;
    if (name.startsWith(needle)) return 1;
    return name.includes(needle) ? 2 : 3;
  };
  return items
    .map((card, index) => ({ card, index, rank: rank(card) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map(({ card }) => card);
}
