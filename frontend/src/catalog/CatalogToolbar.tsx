import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardListParams } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Field } from '@/components/ui/Field';
import { Icon } from '@/components/ui/Icon';
import { Input } from '@/components/ui/Input';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { PER_PAGE_OPTIONS, type CatalogPerPage } from './params';
import styles from './CatalogToolbar.module.css';

const SORT_KEYS: Array<NonNullable<CardListParams['sort']>> = [
  'number',
  'name',
  'price',
  'trend_7d',
  'trend_30d',
  'rarity',
  'energy',
  'power',
  'might',
];

/** Cards per row of the grid (owner feedback 2026-12-10 S7). */
export const MIN_COLUMNS = 1;
export const MAX_COLUMNS = 8;
export const DEFAULT_COLUMNS = 6;

export type CatalogView = 'grid' | 'table';

export type CatalogToolbarProps = {
  activeCount: number;
  total: number;
  showSidebar: boolean;
  showPageSize: boolean;
  sort: string;
  dir: 'asc' | 'desc';
  view: CatalogView;
  perPage: CatalogPerPage;
  tableEnabled: boolean;
  /** Cards per row; the control shows only when `onColumnsChange` is given. */
  columns: number;
  onOpenFilters: () => void;
  onSortChange: (sort: CardListParams['sort']) => void;
  onDirChange: (dir: 'asc' | 'desc') => void;
  onViewChange: (view: CatalogView) => void;
  onPerPageChange: (perPage: CatalogPerPage) => void;
  onColumnsChange?: (columns: number) => void;
};

export function CatalogToolbar({
  activeCount,
  total,
  showSidebar,
  showPageSize,
  sort,
  dir,
  view,
  perPage,
  tableEnabled,
  columns,
  onOpenFilters,
  onSortChange,
  onDirChange,
  onViewChange,
  onPerPageChange,
  onColumnsChange,
}: CatalogToolbarProps) {
  const { t } = useTranslation('cards');

  const translateKey = (key: string) => (t as (key: string) => string)(key);
  const sortOptions = SORT_KEYS.map((key) => ({
    value: key,
    label: translateKey(`catalog.sort.${key}`),
  }));

  return (
    <div className={styles.toolbar}>
      {showSidebar ? (
        <span className={styles.count}>
          {total === 1
            ? t('catalog.count_one', { count: total })
            : t('catalog.count_other', { count: total })}
        </span>
      ) : (
        <Button variant="ghost" size="sm" onClick={onOpenFilters} className={styles.filterButton}>
          {t('catalog.filters.open')}
          {activeCount > 0 && (
            <span className={styles.badge}>
              {activeCount === 1
                ? t('catalog.filters.active_one', { count: activeCount })
                : t('catalog.filters.active_other', { count: activeCount })}
            </span>
          )}
        </Button>
      )}

      <Field label={t('catalog.sort.label')}>
        {(props) => (
          <Select
            {...props}
            value={sort}
            onChange={(event) => onSortChange(event.target.value as CardListParams['sort'])}
          >
            {sortOptions.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </Select>
        )}
      </Field>

      <button
        type="button"
        className={styles.dirButton}
        aria-pressed={dir === 'desc'}
        aria-label={t('catalog.sort.dirLabel')}
        onClick={() => onDirChange(dir === 'asc' ? 'desc' : 'asc')}
      >
        <Icon name="arrow" size={16} className={dir === 'desc' ? styles.dirDesc : styles.dirAsc} />
      </button>

      {showPageSize && (
        <Field label={t('catalog.perPage')}>
          {(props) => (
            <Select
              {...props}
              value={perPage}
              onChange={(event) => onPerPageChange(Number(event.target.value) as CatalogPerPage)}
            >
              {PER_PAGE_OPTIONS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </Select>
          )}
        </Field>
      )}

      <SegmentedControl
        label={t('catalog.view.label')}
        options={[
          { value: 'grid', label: t('catalog.view.grid') },
          { value: 'table', label: t('catalog.view.table'), disabled: !tableEnabled },
        ]}
        value={view}
        onChange={onViewChange}
      />

      {onColumnsChange && <CardsPerRow value={columns} onChange={onColumnsChange} />}
    </div>
  );
}

function isColumnCount(value: number): boolean {
  return Number.isInteger(value) && value >= MIN_COLUMNS && value <= MAX_COLUMNS;
}

/** A slider and a number box that move together (S7). A number out of 1-8 is not applied. */
function CardsPerRow({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  const { t } = useTranslation('cards');
  const id = useId();
  const [draft, setDraft] = useState(String(value));
  const [shown, setShown] = useState(value);
  // The slider moved: the box follows.
  if (shown !== value) {
    setShown(value);
    setDraft(String(value));
  }

  const type = (text: string) => {
    setDraft(text);
    const next = Number(text);
    if (text.trim() !== '' && isColumnCount(next)) onChange(next);
  };

  return (
    <div className={styles.perRow}>
      <label htmlFor={id} className={styles.perRowLabel}>
        {t('catalog.columns.label')}
      </label>
      <div className={styles.perRowControls}>
        <input
          id={id}
          type="range"
          className={styles.perRowRange}
          min={MIN_COLUMNS}
          max={MAX_COLUMNS}
          step={1}
          value={value}
          onChange={(event) => onChange(Number(event.target.value))}
        />
        <Input
          type="number"
          inputMode="numeric"
          className={styles.perRowNumber}
          min={MIN_COLUMNS}
          max={MAX_COLUMNS}
          step={1}
          aria-label={t('catalog.columns.number')}
          value={draft}
          onChange={(event) => type(event.target.value)}
          onBlur={() => setDraft(String(value))}
        />
      </div>
    </div>
  );
}
