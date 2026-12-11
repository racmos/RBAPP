import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { Outlet, useLocation, useNavigate, useParams, useSearchParams } from 'react-router';
import type { CardListParams } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { Sheet } from '@/components/ui/Sheet';
import { useDocumentTitle } from '@/i18n';
import { up } from '@/lib/breakpoints';
import { readStorage, removeStorage, writeStorage } from '@/lib/storage';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { ActiveFilters, CLEARED_FILTERS, countActiveFilters } from './ActiveFilters';
import { CardGrid, CardGridSkeleton } from './CardGrid';
import { CatalogFilters } from './CatalogFilters';
import { CatalogTable } from './CatalogTable';
import {
  CatalogToolbar,
  DEFAULT_COLUMNS,
  MAX_COLUMNS,
  MIN_COLUMNS,
  type CatalogView,
} from './CatalogToolbar';
import type { CardDetailOutletContext } from './context';
import {
  DEFAULT_DIR,
  DEFAULT_PAGE,
  DEFAULT_PER_PAGE,
  DEFAULT_SORT,
  type CatalogPerPage,
  parseCatalogSearch,
  serializeCatalogParams,
  withChange,
} from './params';
import { useCardList, useGameMeta } from './queries';
import { DebouncedInput } from './DebouncedInput';
import { useSearchNavigation } from './useSearchNavigation';
import styles from './CatalogPage.module.css';

const SEARCH_DEBOUNCE_MS = 300;
const VIEW_STORAGE_KEY = 'rb_cards_view';
const COLUMNS_STORAGE_KEY = 'rb_cards_cols';
const SCROLL_STORAGE_KEY = 'rb_cards_scroll';

/** Grid or table; the old List view (and anything else) opens the grid (feedback 2026-12-10 S5). */
function readView(): CatalogView {
  return readStorage(VIEW_STORAGE_KEY) === 'table' ? 'table' : 'grid';
}

function writeView(view: CatalogView): void {
  writeStorage(VIEW_STORAGE_KEY, view);
}

/** Cards per row of the grid from 860 px (S7): a stored 1-8, else 6. */
function readColumns(): number {
  const stored = Number(readStorage(COLUMNS_STORAGE_KEY) ?? '');
  return Number.isInteger(stored) && stored >= MIN_COLUMNS && stored <= MAX_COLUMNS
    ? stored
    : DEFAULT_COLUMNS;
}

function scrollKey(search: string): string {
  return `${SCROLL_STORAGE_KEY}:${search}`;
}

function useCatalogParams() {
  const [searchParams] = useSearchParams();
  const { current, go } = useSearchNavigation();

  const params = useMemo(() => parseCatalogSearch(searchParams), [searchParams]);

  // From the latest URL asked for, which the page may not have rendered yet (L6).
  const setParams = useCallback(
    (patch: Partial<CardListParams>, opts: { replace?: boolean } = {}) =>
      go(serializeCatalogParams(withChange(parseCatalogSearch(current()), patch)), opts),
    [current, go],
  );

  return [params, setParams] as const;
}

export function CatalogPage() {
  const { t } = useTranslation('cards');
  useDocumentTitle(t('catalog.title'));

  const navigate = useNavigate();
  const location = useLocation();
  const { setId } = useParams<{ setId?: string; cardId?: string }>();
  const isMd = useMediaQuery(up('md'));
  const isXl = useMediaQuery(up('xl'));
  const [params, setParams] = useCatalogParams();
  const metaQuery = useGameMeta();
  const listQuery = useCardList(params);
  const resultsRef = useRef<HTMLHeadingElement>(null);

  const [filterOpen, setFilterOpen] = useState(false);
  const [view, setView] = useState<CatalogView>(readView);
  const [columns, setColumns] = useState<number>(readColumns);

  // Scroll restoration: save before leaving to a detail page, restore when back.
  useEffect(() => {
    if (setId) return;
    const key = scrollKey(location.search);
    const saved = readStorage(key, 'session');
    if (saved !== null) {
      const y = Number(saved);
      if (Number.isFinite(y)) {
        window.scrollTo({ top: y });
      }
      removeStorage(key, 'session');
    }
  }, [setId, location.search]);

  const listData = listQuery.data;
  const total = listData?.meta?.total ?? 0;
  const pages = listData?.meta?.pages ?? 0;
  const page = listData?.meta?.page ?? params.page ?? DEFAULT_PAGE;
  const perPage = (params.per_page ?? DEFAULT_PER_PAGE) as CatalogPerPage;
  const facets = listData?.meta?.facets ?? {};
  const items = useMemo(() => listData?.data.items ?? [], [listData]);

  const meta = metaQuery.data;
  const isLoading = listQuery.isLoading;
  const isFetching = listQuery.isFetching;
  const isError = listQuery.isError;
  // S6: the sidebar dims its counts only when a refetch lasts longer than
  // 300 ms, so fast refetches never flicker. The results region keeps the
  // immediate `aria-busy` (F2-h behaviour).
  const [sidebarBusy, setSidebarBusy] = useState(false);
  /* eslint-disable react-hooks/set-state-in-effect -- delayed busy flag reset */
  useEffect(() => {
    if (!isFetching) {
      setSidebarBusy(false);
      return;
    }
    const timer = setTimeout(() => setSidebarBusy(true), 300);
    return () => clearTimeout(timer);
  }, [isFetching]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const activeCount = useMemo(() => countActiveFilters(params), [params]);

  const siblings = useMemo(
    () => items.map((item) => ({ setId: item.set_id, cardId: item.card_id })),
    [items],
  );

  const onClose = useCallback(() => {
    navigate({ pathname: '/cards', search: location.search }, { replace: true });
  }, [navigate, location.search]);

  const context: CardDetailOutletContext =
    setId && isMd ? { presentation: 'modal', siblings, onClose } : { presentation: 'page' };

  const handleViewChange = (value: CatalogView) => {
    setView(value);
    writeView(value);
  };

  const handleColumnsChange = (value: number) => {
    setColumns(value);
    writeStorage(COLUMNS_STORAGE_KEY, String(value));
  };

  const handlePerPageChange = (nextPerPage: CatalogPerPage) => {
    setParams({ per_page: nextPerPage });
  };

  const handleSearchChange = (value: string) => {
    setParams({ q: value || undefined }, { replace: true });
  };

  const handlePageChange = (nextPage: number) => {
    setParams({ page: nextPage });
    resultsRef.current?.focus();
    resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const handleClearFilters = () => {
    setParams(CLEARED_FILTERS);
  };

  const showCatalog = !setId || isMd;
  // The table needs 860 px; below, a stored table view shows the grid.
  const effectiveView: CatalogView = view === 'table' && isMd ? 'table' : 'grid';
  // Cards per row from 860 px (S7); below, the grid fills the width by itself.
  const gridColumns = isMd ? columns : undefined;

  return (
    <>
      {showCatalog && (
        <div
          className={styles.page}
          data-view={effectiveView}
          data-width={effectiveView === 'table' ? 'wide' : undefined}
        >
          <PageHeader
            title={t('catalog.title')}
            subtitle={
              total === 1
                ? t('catalog.count_one', { count: total })
                : t('catalog.count_other', { count: total })
            }
          />

          <div className={styles.layout}>
            {isXl && (
              <CatalogFilters
                mode="sidebar"
                params={params}
                setParams={setParams}
                meta={meta}
                facets={facets}
                total={total}
                isBusy={sidebarBusy}
              />
            )}

            <div className={styles.mainColumn}>
              <SearchInput value={params.q ?? ''} onChange={handleSearchChange} />

              <CatalogToolbar
                activeCount={activeCount}
                total={total}
                showSidebar={isXl}
                showPageSize={isXl}
                sort={params.sort ?? DEFAULT_SORT}
                dir={params.dir ?? DEFAULT_DIR}
                view={effectiveView}
                perPage={perPage}
                tableEnabled={isMd}
                columns={columns}
                onOpenFilters={() => setFilterOpen(true)}
                onSortChange={(sort) => setParams({ sort })}
                onDirChange={(dir) => setParams({ dir })}
                onViewChange={handleViewChange}
                onPerPageChange={handlePerPageChange}
                onColumnsChange={
                  gridColumns !== undefined && effectiveView === 'grid'
                    ? handleColumnsChange
                    : undefined
                }
              />

              <ActiveFilters params={params} setParams={setParams} onClear={handleClearFilters} />

              <h2 ref={resultsRef} tabIndex={-1} className="sr-only">
                {t('catalog.results')}
              </h2>

              <section
                className={styles.results}
                aria-busy={isFetching || undefined}
                aria-live="polite"
                data-dimmed={isFetching && !isLoading ? 'true' : undefined}
              >
                {isLoading && !isError && (
                  <div className={styles.loading}>
                    <span className="sr-only">{t('catalog.loading')}</span>
                    <CardGridSkeleton />
                  </div>
                )}

                {!isLoading && isError && (
                  <ErrorState
                    message={listQuery.error?.message ?? t('catalog.loading')}
                    onRetry={() => listQuery.refetch()}
                  />
                )}

                {!isLoading && !isError && total === 0 && (
                  <EmptyState
                    icon="info"
                    title={t('catalog.empty.title')}
                    body={t('catalog.empty.body')}
                    action={{ label: t('catalog.filters.clearAll'), onAction: handleClearFilters }}
                  />
                )}

                {!isLoading && !isError && total > 0 && (
                  <>
                    {effectiveView === 'table' ? (
                      <CatalogTable
                        items={items}
                        sort={params.sort ?? DEFAULT_SORT}
                        dir={params.dir ?? DEFAULT_DIR}
                        onSort={(sort, dir) => setParams({ sort, dir })}
                        isWide={isXl}
                      />
                    ) : (
                      <CardGrid
                        items={items}
                        label={t('catalog.results')}
                        action={{
                          kind: 'link',
                          search: location.search,
                          onBeforeNavigate: saveScroll,
                        }}
                        columns={gridColumns}
                      />
                    )}
                    {pages > 1 && (
                      <div className={styles.pagination}>
                        <Pagination page={page} pages={pages} onChange={handlePageChange} />
                      </div>
                    )}
                  </>
                )}
              </section>
            </div>
          </div>

          {!isXl && (
            <Sheet
              open={filterOpen}
              onClose={() => setFilterOpen(false)}
              title={t('catalog.filters.title')}
            >
              <CatalogFilters
                mode="sheet"
                params={params}
                setParams={setParams}
                meta={meta}
                facets={facets}
                total={total}
                resultsRef={resultsRef}
                onClose={() => setFilterOpen(false)}
              />
              <div className={styles.sheetFooter}>
                <Button variant="ghost" onClick={handleClearFilters}>
                  {t('catalog.filters.clear')}
                </Button>
                <Button
                  onClick={() => {
                    setFilterOpen(false);
                    resultsRef.current?.focus();
                    resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                  }}
                >
                  {total === 1
                    ? t('catalog.filters.show_one', { count: total })
                    : t('catalog.filters.show_other', { count: total })}
                </Button>
              </div>
            </Sheet>
          )}
        </div>
      )}

      <Outlet context={context} />
    </>
  );
}

function saveScroll(): void {
  writeStorage(scrollKey(window.location.search), String(window.scrollY), 'session');
}

type SearchInputProps = {
  value: string;
  onChange: (value: string) => void;
};

function SearchInput({ value, onChange }: SearchInputProps) {
  const { t } = useTranslation('cards');
  const id = useId();

  return (
    <form
      onSubmit={(event: FormEvent<HTMLFormElement>) => event.preventDefault()}
      className={styles.search}
    >
      <label htmlFor={id} className="sr-only">
        {t('catalog.search.label')}
      </label>
      <DebouncedInput
        id={id}
        type="search"
        enterKeyHint="search"
        placeholder={t('catalog.search.placeholder')}
        value={value}
        delay={SEARCH_DEBOUNCE_MS}
        onCommit={onChange}
      />
    </form>
  );
}
