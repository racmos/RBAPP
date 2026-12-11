import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { CollectionFacets, CollectionParams, GameMeta, StorageLocation } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { CollapsibleGroup, useOpenGroups } from '@/components/ui/CollapsibleGroup';
import { ChipGroup, FilterChip } from '@/components/ui/FilterChip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { useEnumLabel } from '@/i18n';
import { sortSetsNewestFirst } from '@/lib/sets';
import { activeFilterCount } from './params';
import styles from './CollectionFilters.module.css';

type ListKey = 'set' | 'domain' | 'type' | 'rarity' | 'condition' | 'language' | 'location';

/** Where the open groups are remembered, for the sidebar and the sheet alike (S12). */
const FACETS_KEY = 'rb_collection_facets';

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
] as const;

type GroupId = (typeof GROUP_IDS)[number];

type CollectionFiltersProps = {
  params: CollectionParams;
  setParams: (patch: Partial<CollectionParams>) => void;
  meta: GameMeta | undefined;
  facets: CollectionFacets;
  total: number;
  onClear: () => void;
  /** The user's storage locations in their order (F16); no group when there are none. */
  locations?: StorageLocation[];
  /** The sheet's "show" button; a sidebar has none. */
  onClose?: () => void;
  variant?: 'sheet' | 'sidebar';
};

/** The filters set inside a group: a collapsed group shows it is filtering (S12). */
function activeInGroup(id: GroupId, params: CollectionParams): number {
  switch (id) {
    case 'foil':
      return params.foil && params.foil !== 'any' ? 1 : 0;
    case 'selling':
    case 'has_purchase':
      return params[id] && params[id] !== 'any' ? 1 : 0;
    default:
      return params[id]?.length ?? 0;
  }
}

/**
 * The filters of the collection, in the sidebar or the sheet (F3-g S4): collapsible groups like
 * the Cards filters, collapsed until the user opens them (owner feedback 2026-12-10 S12). Each
 * group's heading says what it filters (S24) and a collapsed group that filters shows how many.
 */
export function CollectionFilters({
  params,
  setParams,
  meta,
  facets,
  total,
  onClear,
  locations = [],
  onClose,
  variant = 'sheet',
}: CollectionFiltersProps) {
  const { t } = useTranslation('collection');
  const { label } = useEnumLabel();
  const [openGroups, toggleGroup] = useOpenGroups(FACETS_KEY, GROUP_IDS);

  const toggle = (key: ListKey, value: string) => {
    const current = params[key] ?? [];
    const next = current.includes(value)
      ? current.filter((item) => item !== value)
      : [...current, value];
    setParams({ [key]: next.length > 0 ? next : undefined });
  };

  // The group heading shows the legend: the chip group keeps it for assistive technology only.
  const chips = (
    key: ListKey,
    legend: string,
    values: string[],
    text: (value: string) => string,
    counts?: Record<string, number>,
  ) => (
    <ChipGroup legend={legend} hideLegend>
      {values.map((value) => (
        <FilterChip
          key={value}
          label={text(value)}
          count={counts?.[value]}
          pressed={params[key]?.includes(value) ?? false}
          onClick={() => toggle(key, value)}
        />
      ))}
    </ChipGroup>
  );

  // The tri-states are named by the visible group heading (S24).
  const tri = (key: 'selling' | 'has_purchase', titleId: string) => (
    <SegmentedControl
      labelledBy={titleId}
      options={[
        { value: 'any', label: t('filters.any') },
        { value: 'yes', label: t('filters.yes') },
        { value: 'no', label: t('filters.no') },
      ]}
      value={params[key] ?? 'any'}
      onChange={(value) => setParams({ [key]: value === 'any' ? undefined : value })}
    />
  );

  const active = activeFilterCount(params);
  // the user's codes in their order, then any code of the URL they do not have (any more)
  const codes = locations.map((location) => location.code);
  const locationCodes = [
    ...codes,
    ...(params.location ?? []).filter((code) => !codes.includes(code)),
  ];

  const groups: {
    id: GroupId;
    title: string;
    render: (ids: { titleId: string }) => ReactNode;
  }[] = [
    {
      id: 'set',
      title: t('filters.set'),
      render: () =>
        chips(
          'set',
          t('filters.set'),
          sortSetsNewestFirst(meta?.sets ?? [], (set) => set.released_on).map((set) => set.id),
          (v) => v,
          facets.set,
        ),
    },
    {
      id: 'domain',
      title: t('filters.domain'),
      render: () =>
        chips('domain', t('filters.domain'), meta?.domains ?? [], (v) => label('domain', v)),
    },
    {
      id: 'type',
      title: t('filters.type'),
      render: () => chips('type', t('filters.type'), meta?.types ?? [], (v) => label('type', v)),
    },
    {
      id: 'rarity',
      title: t('filters.rarity'),
      render: () =>
        chips(
          'rarity',
          t('filters.rarity'),
          meta?.rarities ?? [],
          (v) => label('rarity', v),
          facets.rarity,
        ),
    },
    {
      id: 'foil',
      title: t('filters.foil'),
      render: ({ titleId }) => (
        <SegmentedControl
          labelledBy={titleId}
          options={[
            { value: 'any', label: t('filters.foilAny') },
            { value: 'foil', label: t('filters.foilOnly') },
            { value: 'nonfoil', label: t('filters.nonfoilOnly') },
          ]}
          value={params.foil ?? 'any'}
          onChange={(value) => setParams({ foil: value === 'any' ? undefined : value })}
        />
      ),
    },
    {
      id: 'selling',
      title: t('filters.selling'),
      render: ({ titleId }) => tri('selling', titleId),
    },
    {
      id: 'condition',
      title: t('filters.condition'),
      render: () =>
        chips(
          'condition',
          t('filters.condition'),
          meta?.conditions ?? [],
          (v) => label('condition', v),
          facets.condition,
        ),
    },
    {
      id: 'language',
      title: t('filters.language'),
      render: () =>
        chips(
          'language',
          t('filters.language'),
          meta?.languages ?? [],
          (v) => label('language', v),
          facets.language,
        ),
    },
    {
      id: 'location',
      title: t('filters.location'),
      render: () => chips('location', t('filters.location'), locationCodes, (v) => v),
    },
    {
      id: 'has_purchase',
      title: t('filters.hasPurchase'),
      render: ({ titleId }) => tri('has_purchase', titleId),
    },
  ];

  return (
    <div className={styles.body}>
      <div className={styles.groups}>
        {groups
          // no location group when the user has none and the URL names none
          .filter((group) => group.id !== 'location' || locationCodes.length > 0)
          .map((group) => {
            const count = activeInGroup(group.id, params);
            return (
              <CollapsibleGroup
                key={group.id}
                title={group.title}
                open={openGroups.includes(group.id)}
                onToggle={() => toggleGroup(group.id)}
                activeCount={count}
                activeLabel={
                  count === 1
                    ? t('filters.active_one', { count })
                    : t('filters.active_other', { count })
                }
              >
                {group.render}
              </CollapsibleGroup>
            );
          })}
      </div>
      <div className={styles.footer}>
        <Button variant="ghost" disabled={active === 0} onClick={onClear}>
          {t('clearFilters')}
        </Button>
        {variant === 'sheet' && onClose && (
          <Button onClick={onClose}>{t('filters.show', { count: total })}</Button>
        )}
      </div>
    </div>
  );
}
