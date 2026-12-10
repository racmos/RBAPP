import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardListParams } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { FilterChip } from '@/components/ui/FilterChip';
import { useEnumLabel } from '@/i18n';
import styles from './ActiveFilters.module.css';

/** The patch "Clear all" sends: every filter back to its default, sort and page size kept. */
export const CLEARED_FILTERS: Partial<CardListParams> = {
  q: undefined,
  text: undefined,
  set: undefined,
  domain: undefined,
  type: undefined,
  supertype: undefined,
  exclude_supertype: undefined,
  rarity: undefined,
  tag: undefined,
  domain_match: 'any',
  energy_min: undefined,
  energy_max: undefined,
  power_min: undefined,
  power_max: undefined,
  might_min: undefined,
  might_max: undefined,
  price_min: undefined,
  price_max: undefined,
  owned: 'any',
  banned_in: undefined,
  base_only: undefined,
};

/** How many filters are set (the "Filters" button count). */
export function countActiveFilters(params: CardListParams): number {
  let count = 0;
  if (params.q) count++;
  if (params.text) count++;
  count += params.set?.length ?? 0;
  count += params.domain?.length ?? 0;
  count += params.type?.length ?? 0;
  count += params.supertype?.length ?? 0;
  count += params.exclude_supertype?.length ?? 0;
  count += params.rarity?.length ?? 0;
  count += params.tag?.length ?? 0;
  if (params.domain_match && params.domain_match !== 'any') count++;
  if (params.energy_min !== undefined) count++;
  if (params.energy_max !== undefined) count++;
  if (params.power_min !== undefined) count++;
  if (params.power_max !== undefined) count++;
  if (params.might_min !== undefined) count++;
  if (params.might_max !== undefined) count++;
  if (params.price_min !== undefined) count++;
  if (params.price_max !== undefined) count++;
  if (params.owned && params.owned !== 'any') count++;
  if (params.banned_in) count++;
  if (params.base_only) count++;
  return count;
}

/** The active filters as removable chips, with "Clear all" (F2-h). */
type ActiveFiltersProps = {
  params: CardListParams;
  setParams: (patch: Partial<CardListParams>) => void;
  onClear: () => void;
};

export function ActiveFilters({ params, setParams, onClear }: ActiveFiltersProps) {
  const { t } = useTranslation('cards');
  const { label } = useEnumLabel();
  const translate = useCallback((key: string) => (t as (key: string) => string)(key), [t]);
  const chips = useMemo(() => buildChips(params, label, translate), [params, label, translate]);

  if (chips.length === 0) return null;

  return (
    <div className={styles.activeFilters}>
      <div
        className={styles.chipList}
        role="list"
        aria-label={t('catalog.filters.active_other', { count: chips.length })}
      >
        {chips.map((chip) => (
          <span key={chip.key} role="listitem">
            <FilterChip
              label={chip.label}
              onRemove={{
                'aria-label': t('catalog.filters.remove', { label: chip.label }),
                onClick: () => setParams(chip.remove()),
              }}
            />
          </span>
        ))}
      </div>
      <Button variant="ghost" size="sm" onClick={onClear}>
        {t('catalog.filters.clearAll')}
      </Button>
    </div>
  );
}

type ChipDef = {
  key: string;
  label: string;
  remove: () => Partial<CardListParams>;
};

function buildChips(
  params: CardListParams,
  translateValue: (kind: 'domain' | 'type' | 'supertype' | 'rarity', value: string) => string,
  t: (key: string, options?: Record<string, unknown>) => string,
): ChipDef[] {
  const chips: ChipDef[] = [];

  if (params.q) {
    chips.push({ key: 'q', label: `"${params.q}"`, remove: () => ({ q: undefined }) });
  }
  if (params.text) {
    chips.push({ key: 'text', label: `"${params.text}"`, remove: () => ({ text: undefined }) });
  }

  const listChip = (
    key: keyof CardListParams,
    values: string[] | undefined,
    translateValue: (v: string) => string,
  ) => {
    if (!values) return;
    for (const value of values) {
      chips.push({
        key: `${key}:${value}`,
        label: translateValue(value),
        remove: () => ({ [key]: values.filter((v) => v !== value) }),
      });
    }
  };

  listChip('set', params.set, (v) => v);
  listChip('domain', params.domain, (v) => translateValue('domain', v));
  listChip('type', params.type, (v) => translateValue('type', v));
  listChip('supertype', params.supertype, (v) => translateValue('supertype', v));
  listChip('rarity', params.rarity, (v) => translateValue('rarity', v));
  listChip('tag', params.tag, (v) => v);

  if (params.domain_match && params.domain_match !== 'any') {
    chips.push({
      key: 'domain_match',
      label: t(`catalog.facet.${params.domain_match}` as never),
      remove: () => ({ domain_match: 'any' }),
    });
  }

  const rangeChip = (
    key:
      | 'energy_min'
      | 'energy_max'
      | 'power_min'
      | 'power_max'
      | 'might_min'
      | 'might_max'
      | 'price_min'
      | 'price_max',
    labelKey: string,
  ) => {
    const value = params[key];
    if (value === undefined) return;
    const isMin = key.endsWith('_min');
    const label = t(`catalog.facet.${labelKey}` as never);
    chips.push({
      key,
      label: t(isMin ? 'catalog.chip.min' : 'catalog.chip.max', { label, value }),
      remove: () => ({ [key]: undefined }),
    });
  };

  rangeChip('energy_min', 'energy');
  rangeChip('energy_max', 'energy');
  rangeChip('power_min', 'power');
  rangeChip('power_max', 'power');
  rangeChip('might_min', 'might');
  rangeChip('might_max', 'might');
  rangeChip('price_min', 'price');
  rangeChip('price_max', 'price');

  if (params.owned && params.owned !== 'any') {
    chips.push({
      key: 'owned',
      label: t(`catalog.facet.owned${params.owned === 'owned' ? 'Owned' : 'Missing'}` as never),
      remove: () => ({ owned: 'any' }),
    });
  }

  if (params.banned_in) {
    chips.push({
      key: 'banned_in',
      label: t(
        `catalog.facet.banned${params.banned_in === '1v1' ? '1v1' : params.banned_in === '2v2' ? '2v2' : 'Any'}` as never,
      ),
      remove: () => ({ banned_in: undefined }),
    });
  }

  if (params.base_only) {
    chips.push({
      key: 'base_only',
      label: t('catalog.facet.baseOnly'),
      remove: () => ({ base_only: undefined }),
    });
  }

  return chips;
}
