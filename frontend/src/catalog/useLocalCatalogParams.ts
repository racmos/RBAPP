import { useCallback, useState } from 'react';
import type { CardListParams } from '@/api/types';
import { DEFAULT_PER_PAGE, withChange } from './params';

/**
 * The Cards page params kept in component state instead of the URL, for a card browser inside a
 * dialog (feedback 2026-12-10 S11): the same patches, and any change but the page goes back to
 * page 1.
 */
export function useLocalCatalogParams(initial: CardListParams = {}) {
  const [params, setAll] = useState<CardListParams>(() => ({
    per_page: DEFAULT_PER_PAGE,
    ...initial,
  }));
  const setParams = useCallback(
    (patch: Partial<CardListParams>) => setAll((current) => withChange(current, patch)),
    [],
  );
  return [params, setParams] as const;
}
