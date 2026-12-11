import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type Ref } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardListParams, CardSummary } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Pagination } from '@/components/ui/Pagination';
import { Sheet } from '@/components/ui/Sheet';
import { up } from '@/lib/breakpoints';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { ActiveFilters, CLEARED_FILTERS, countActiveFilters } from './ActiveFilters';
import { CardGrid, CardGridSkeleton } from './CardGrid';
import { CatalogFilters } from './CatalogFilters';
import { DebouncedInput } from './DebouncedInput';
import { DEFAULT_PAGE } from './params';
import { useCardList, useGameMeta } from './queries';
import { rankByName } from './rankByName';
import styles from './CardBrowser.module.css';

const SEARCH_DEBOUNCE_MS = 300;

export type CardBrowserProps = {
  /** The Cards page params, held by the caller (`useLocalCatalogParams`). */
  params: CardListParams;
  setParams: (patch: Partial<CardListParams>) => void;
  /** The chosen card's key: its tile shows pressed. */
  selectedKey: string | null;
  /** A tile was clicked. */
  onSelect: (card: CardSummary) => void;
  /** Enter in the search chose the best name match of the results. */
  onPick: (card: CardSummary) => void;
  searchRef?: Ref<HTMLInputElement>;
  className?: string;
};

/**
 * The Cards page as a card chooser (feedback 2026-12-10 S11): the search, the same filters
 * (beside the results from 1240 px, in a sheet below), the active filter chips, the card grid
 * whose tiles choose a card, and the pages. Its params live in the caller's state, not the URL.
 */
export function CardBrowser({
  params,
  setParams,
  selectedKey,
  onSelect,
  onPick,
  searchRef,
  className,
}: CardBrowserProps) {
  const { t } = useTranslation('cards');
  const searchId = useId();
  const isXl = useMediaQuery(up('xl'));
  const [filtersOpen, setFiltersOpen] = useState(false);
  const meta = useGameMeta();
  const list = useCardList(params);
  const resultsRef = useRef<HTMLElement>(null);

  const items = useMemo(() => list.data?.data.items ?? [], [list.data]);
  const total = list.data?.meta?.total ?? 0;
  const pages = list.data?.meta?.pages ?? 0;
  const page = list.data?.meta?.page ?? params.page ?? DEFAULT_PAGE;
  const facets = list.data?.meta?.facets ?? {};
  const settled = Boolean(list.data) && !list.isPlaceholderData && !list.isFetching;
  const activeCount = countActiveFilters(params);
  const query = params.q ?? '';

  // Enter waits for the results of what was typed, then chooses the best name match.
  const pickFor = useRef<string | null>(null);
  const pick = useRef(onPick);
  useEffect(() => {
    pick.current = onPick;
  });
  useEffect(() => {
    if (pickFor.current === null || !settled || pickFor.current !== query) return;
    pickFor.current = null;
    const best = rankByName(items, query)[0];
    if (best) pick.current(best);
  }, [settled, items, query]);

  const onSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter') return;
    const typed = event.currentTarget.value;
    if (typed === query && settled) {
      const best = rankByName(items, query)[0];
      if (best) onPick(best);
      return;
    }
    pickFor.current = typed; // the input commits it right after this handler
  };

  const clear = () => setParams(CLEARED_FILTERS);
  const goToPage = (next: number) => {
    setParams({ page: next });
    resultsRef.current?.scrollIntoView?.({ block: 'start' });
  };

  return (
    <div
      className={[styles.root, className].filter(Boolean).join(' ')}
      data-sidebar={isXl || undefined}
    >
      {isXl && (
        <div className={styles.sidebar}>
          <CatalogFilters
            mode="sidebar"
            scope="add"
            params={params}
            setParams={setParams}
            meta={meta.data}
            facets={facets}
            total={total}
          />
        </div>
      )}

      <div className={styles.main}>
        <form className={styles.search} role="search" onSubmit={(event) => event.preventDefault()}>
          <label htmlFor={searchId} className="sr-only">
            {t('catalog.search.label')}
          </label>
          <DebouncedInput
            id={searchId}
            ref={searchRef}
            type="search"
            enterKeyHint="search"
            data-autofocus
            placeholder={t('catalog.search.placeholder')}
            value={query}
            delay={SEARCH_DEBOUNCE_MS}
            onCommit={(value) => setParams({ q: value || undefined })}
            onKeyDown={onSearchKey}
          />
        </form>

        <div className={styles.bar}>
          {!isXl && (
            <Button variant="ghost" size="sm" onClick={() => setFiltersOpen(true)}>
              {activeCount > 0
                ? `${t('catalog.filters.open')} (${activeCount})`
                : t('catalog.filters.open')}
            </Button>
          )}
          <p className={styles.count}>
            {total === 1
              ? t('catalog.count_one', { count: total })
              : t('catalog.count_other', { count: total })}
          </p>
        </div>

        <ActiveFilters params={params} setParams={setParams} onClear={clear} />

        <section
          ref={resultsRef}
          className={styles.results}
          aria-label={t('catalog.results')}
          aria-busy={list.isFetching || undefined}
          data-dimmed={list.isFetching && !list.isLoading ? 'true' : undefined}
        >
          {list.isLoading && <CardGridSkeleton />}
          {!list.isLoading && list.isError && (
            <ErrorState
              message={list.error?.message ?? t('catalog.loading')}
              onRetry={() => list.refetch()}
            />
          )}
          {!list.isLoading && !list.isError && total === 0 && (
            <EmptyState
              icon="info"
              title={t('catalog.empty.title')}
              body={t('catalog.empty.body')}
              action={{ label: t('catalog.filters.clearAll'), onAction: clear }}
            />
          )}
          {!list.isLoading && !list.isError && total > 0 && (
            <>
              <CardGrid
                items={items}
                label={t('catalog.results')}
                action={{ kind: 'select', selectedKey, onSelect }}
              />
              {pages > 1 && (
                <div className={styles.pagination}>
                  <Pagination page={page} pages={pages} onChange={goToPage} />
                </div>
              )}
            </>
          )}
        </section>
      </div>

      {!isXl && (
        <Sheet
          open={filtersOpen}
          onClose={() => setFiltersOpen(false)}
          title={t('catalog.filters.title')}
        >
          <CatalogFilters
            mode="sheet"
            scope="add"
            params={params}
            setParams={setParams}
            meta={meta.data}
            facets={facets}
            total={total}
          />
          <div className={styles.sheetFooter}>
            <Button variant="ghost" onClick={clear}>
              {t('catalog.filters.clear')}
            </Button>
            <Button onClick={() => setFiltersOpen(false)}>
              {total === 1
                ? t('catalog.filters.show_one', { count: total })
                : t('catalog.filters.show_other', { count: total })}
            </Button>
          </div>
        </Sheet>
      )}
    </div>
  );
}
