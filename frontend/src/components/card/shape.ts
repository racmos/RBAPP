import type { CardSummary } from '@/api/types';
import type { CardShape } from './CardImage';

/** A battlefield is printed sideways: its image box is landscape (owner feedback 2026-12-10 S3). */
export function cardShape(
  card: Pick<CardSummary, 'type'> & Partial<Pick<CardSummary, 'types'>>,
): CardShape {
  return card.type === 'Battlefield' || card.types?.includes('Battlefield')
    ? 'landscape'
    : 'portrait';
}
