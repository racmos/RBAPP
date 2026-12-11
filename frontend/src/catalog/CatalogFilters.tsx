import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardFacets, CardListParams, GameMeta } from '@/api/types';
import { Checkbox } from '@/components/ui/Checkbox';
import { CollapsibleGroup, useOpenGroups } from '@/components/ui/CollapsibleGroup';
import { ChipGroup, FilterChip } from '@/components/ui/FilterChip';
import { Field } from '@/components/ui/Field';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { SidePanel } from '@/components/ui/SidePanel';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { useEnumLabel } from '@/i18n';
import { domainColor, rarityColor } from '@/lib/domains';
import { sortSetsNewestFirst } from '@/lib/sets';
import { DebouncedInput } from './DebouncedInput';
import styles from './CatalogFilters.module.css';

const INPUT_DEBOUNCE_MS = 300;
/** Where the open groups and the folded panel are remembered: the Cards page or the add dialog. */
export type CatalogFiltersScope = 'cards' | 'add';
const facetStorageKey = (scope: CatalogFiltersScope) => `rb_${scope}_facets`;

const GROUP_IDS = [
  'set',
  'domain',
  'type',
  'supertype',
  'rarity',
  'energy',
  'power',
  'might',
  'price',
  'owned',
  'banned',
  'base',
  'text',
  'tags',
] as const;

type GroupId = (typeof GROUP_IDS)[number];

export type CatalogFiltersProps = {
  mode: 'sheet' | 'sidebar';
  params: CardListParams;
  setParams: (patch: Partial<CardListParams>) => void;
  meta: GameMeta | undefined;
  facets: CardFacets;
  total: number;
  resultsRef?: React.RefObject<HTMLElement | null>;
  onClose?: () => void;
  isBusy?: boolean;
  /** `add`: the add to collection dialog keeps its own open groups (feedback 2026-12-10 S11). */
  scope?: CatalogFiltersScope;
};

const countSet = (...values: unknown[]) =>
  values.filter((value) => value !== undefined && value !== null && value !== '').length;

/** The filters set inside each group: a collapsed group shows it is filtering (S12). */
function activeInGroup(id: GroupId, params: CardListParams): number {
  switch (id) {
    case 'set':
      return params.set?.length ?? 0;
    case 'domain':
      return params.domain?.length ?? 0;
    case 'type':
      return params.type?.length ?? 0;
    case 'supertype':
      return (params.supertype?.length ?? 0) + (params.exclude_supertype?.length ?? 0);
    case 'rarity':
      return params.rarity?.length ?? 0;
    case 'energy':
      return countSet(params.energy_min, params.energy_max);
    case 'power':
      return countSet(params.power_min, params.power_max);
    case 'might':
      return countSet(params.might_min, params.might_max);
    case 'price':
      return countSet(params.price_min, params.price_max);
    case 'owned':
      return params.owned && params.owned !== 'any' ? 1 : 0;
    case 'banned':
      return countSet(params.banned_in);
    case 'base':
      return params.base_only ? 1 : 0;
    case 'text':
      return countSet(params.text);
    case 'tags':
      return params.tag?.length ?? 0;
  }
}

export function CatalogFilters({
  mode,
  params,
  setParams,
  meta,
  facets,
  isBusy,
  scope = 'cards',
}: CatalogFiltersProps) {
  const { t } = useTranslation('cards');
  const { label } = useEnumLabel();
  // Sidebar and sheet name each group with its collapsible heading (feedback 2026-12-10 S12),
  // so the group's own legend or label is kept for assistive technology only (one visible
  // heading per group, S18 g).
  // One remembered set of open groups per page, shared by its sidebar and its sheet.
  const [openGroups, toggleGroup] = useOpenGroups(facetStorageKey(scope), GROUP_IDS);

  const toggleArray = useCallback(
    (
      key: 'set' | 'domain' | 'type' | 'supertype' | 'exclude_supertype' | 'rarity' | 'tag',
      value: string,
    ) => {
      const current = params[key] ?? [];
      if (current.includes(value)) {
        setParams({ [key]: current.filter((v) => v !== value) });
      } else {
        setParams({ [key]: [...current, value] });
      }
    },
    [params, setParams],
  );

  const showCount = useCallback(
    (facet: Record<string, number> | undefined, value: string): number | undefined => {
      const count = facet?.[value];
      return count === undefined ? undefined : count;
    },
    [],
  );

  const sets = sortSetsNewestFirst(meta?.sets ?? [], (set) => set.released_on);

  const renderSet = () => (
    <div className={styles.group}>
      <div className={styles.checkList}>
        {sets.map((set) => (
          <Checkbox
            key={set.id}
            label={`${set.name} (${showCount(facets.set, set.id) ?? 0})`}
            checked={params.set?.includes(set.id) ?? false}
            onChange={() => toggleArray('set', set.id)}
          />
        ))}
      </div>
    </div>
  );

  const renderDomain = () => (
    <>
      <ChipGroup legend={t('catalog.facet.domain')} hideLegend>
        {meta?.domains.map((domain) => {
          const selected = params.domain?.includes(domain) ?? false;
          const count = showCount(facets.domain, domain);
          return (
            <FilterChip
              key={domain}
              label={label('domain', domain)}
              count={count}
              pressed={selected}
              color={domainColor(domain)}
              onClick={() => toggleArray('domain', domain)}
            />
          );
        })}
      </ChipGroup>
      <div className={styles.matchControl}>
        <SegmentedControl
          label={t('catalog.facet.domainMatch')}
          showLabel
          options={[
            { value: 'any', label: t('catalog.facet.any') },
            { value: 'all', label: t('catalog.facet.all') },
            { value: 'subset', label: t('catalog.facet.subset') },
          ]}
          value={params.domain_match ?? 'any'}
          onChange={(value) => setParams({ domain_match: value as 'any' | 'all' | 'subset' })}
        />
      </div>
    </>
  );

  const renderType = () => (
    <ChipGroup legend={t('catalog.facet.type')} hideLegend>
      {meta?.types.map((type) => {
        const selected = params.type?.includes(type) ?? false;
        return (
          <FilterChip
            key={type}
            label={label('type', type)}
            count={showCount(facets.type, type)}
            pressed={selected}
            onClick={() => toggleArray('type', type)}
          />
        );
      })}
    </ChipGroup>
  );

  const renderSupertype = () => (
    <ChipGroup legend={t('catalog.facet.supertype')} hideLegend>
      {meta?.supertypes.map((supertype) => {
        const selected = params.supertype?.includes(supertype) ?? false;
        return (
          <FilterChip
            key={supertype}
            label={label('supertype', supertype)}
            count={showCount(facets.supertype, supertype)}
            pressed={selected}
            onClick={() => toggleArray('supertype', supertype)}
          />
        );
      })}
    </ChipGroup>
  );

  const renderRarity = () => (
    <ChipGroup legend={t('catalog.facet.rarity')} hideLegend>
      {meta?.rarities.map((rarity) => {
        const selected = params.rarity?.includes(rarity) ?? false;
        return (
          <FilterChip
            key={rarity}
            label={label('rarity', rarity)}
            count={showCount(facets.rarity, rarity)}
            pressed={selected}
            color={rarityColor(rarity)}
            onClick={() => toggleArray('rarity', rarity)}
          />
        );
      })}
    </ChipGroup>
  );

  const renderTags = () => (
    <ChipGroup legend={t('catalog.facet.tags')} hideLegend>
      {facets.tag?.map(({ tag, count }) => {
        const selected = params.tag?.includes(tag) ?? false;
        return (
          <FilterChip
            key={tag}
            label={tag}
            count={count}
            pressed={selected}
            onClick={() => toggleArray('tag', tag)}
          />
        );
      })}
    </ChipGroup>
  );

  const renderRange = (
    rangeKey: 'energy' | 'power' | 'might' | 'price',
    minKey: 'energy_min' | 'power_min' | 'might_min' | 'price_min',
    maxKey: 'energy_max' | 'power_max' | 'might_max' | 'price_max',
    step?: number,
  ) => (
    <RangeGroup
      label={t(`catalog.facet.${rangeKey}` as never)}
      minKey={minKey}
      maxKey={maxKey}
      min={params[minKey]}
      max={params[maxKey]}
      step={step}
      hideLegend
      onChange={setParams}
    />
  );

  // The group heading shows "Collection" and names the tri-state (S24, S12).
  const renderOwned = (titleId: string) => (
    <SegmentedControl
      labelledBy={titleId}
      options={[
        { value: 'any', label: t('catalog.facet.ownedAny') },
        { value: 'owned', label: t('catalog.facet.ownedOwned') },
        { value: 'missing', label: t('catalog.facet.ownedMissing') },
      ]}
      value={params.owned ?? 'any'}
      onChange={(value) => setParams({ owned: value as 'any' | 'owned' | 'missing' })}
    />
  );

  const bannedSelect = (props: { id?: string; 'aria-label'?: string }) => (
    <Select
      {...props}
      value={params.banned_in ?? ''}
      onChange={(event) =>
        setParams({
          banned_in: event.target.value ? (event.target.value as '1v1' | '2v2' | 'any') : undefined,
        })
      }
    >
      <option value="">{t('catalog.facet.bannedNone')}</option>
      <option value="1v1">{t('catalog.facet.banned1v1')}</option>
      <option value="2v2">{t('catalog.facet.banned2v2')}</option>
      <option value="any">{t('catalog.facet.bannedAny')}</option>
    </Select>
  );

  const renderBanned = () => bannedSelect({ 'aria-label': t('catalog.facet.banned') });

  const renderBase = () => (
    <Switch
      label={t('catalog.facet.baseOnly')}
      checked={params.base_only ?? false}
      onCheckedChange={(checked) => setParams({ base_only: checked || undefined })}
    />
  );

  const textInput = (props: { id?: string; 'aria-label'?: string }) => (
    <DebouncedInput
      {...props}
      type="search"
      value={params.text ?? ''}
      delay={INPUT_DEBOUNCE_MS}
      onCommit={(next) => setParams({ text: next || undefined })}
    />
  );

  const renderText = () => textInput({ 'aria-label': t('catalog.facet.text') });

  const groups: {
    id: GroupId;
    title: string;
    render: (ids: { titleId: string }) => React.ReactNode;
  }[] = useMemo(
    () => [
      { id: 'set', title: t('catalog.facet.set'), render: () => renderSet() },
      { id: 'domain', title: t('catalog.facet.domain'), render: () => renderDomain() },
      { id: 'type', title: t('catalog.facet.type'), render: () => renderType() },
      { id: 'supertype', title: t('catalog.facet.supertype'), render: () => renderSupertype() },
      { id: 'rarity', title: t('catalog.facet.rarity'), render: () => renderRarity() },
      {
        id: 'energy',
        title: t('catalog.facet.energy'),
        render: () => renderRange('energy', 'energy_min', 'energy_max'),
      },
      {
        id: 'power',
        title: t('catalog.facet.power'),
        render: () => renderRange('power', 'power_min', 'power_max'),
      },
      {
        id: 'might',
        title: t('catalog.facet.might'),
        render: () => renderRange('might', 'might_min', 'might_max'),
      },
      {
        id: 'price',
        title: t('catalog.facet.price'),
        render: () => renderRange('price', 'price_min', 'price_max', 0.01),
      },
      {
        id: 'owned',
        title: t('catalog.facet.owned'),
        render: ({ titleId }) => renderOwned(titleId),
      },
      { id: 'banned', title: t('catalog.facet.banned'), render: () => renderBanned() },
      { id: 'base', title: t('catalog.facet.baseOnly'), render: () => renderBase() },
      { id: 'text', title: t('catalog.facet.text'), render: () => renderText() },
      { id: 'tags', title: t('catalog.facet.tags'), render: () => renderTags() },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [t, label, mode, meta, facets, params, setParams, toggleArray, showCount],
  );

  const activeLabel = (count: number) =>
    count === 1
      ? t('catalog.filters.active_one', { count })
      : t('catalog.filters.active_other', { count });

  const body = groups.map((group) => {
    // A switch is named by its own label: wrapping it in a collapsible would repeat it.
    if (group.id === 'base') {
      return <div key={group.id}>{group.render({ titleId: '' })}</div>;
    }
    const active = activeInGroup(group.id, params);
    return (
      <CollapsibleGroup
        key={group.id}
        title={group.title}
        open={openGroups.includes(group.id)}
        onToggle={() => toggleGroup(group.id)}
        activeCount={active}
        activeLabel={activeLabel(active)}
      >
        {group.render}
      </CollapsibleGroup>
    );
  });

  if (mode === 'sheet') {
    return <div className={styles.sheetBody}>{body}</div>;
  }

  return (
    // Folds away to its toggle (S23). No "Clear filters" here: the active filters row above the
    // results has the only one (S24 r).
    <SidePanel
      id={`${scope}-filters`}
      kind="filters"
      label={t('catalog.filters.title')}
      className={styles.sidebar}
      data-testid={scope === 'cards' ? 'catalog-sidebar' : `${scope}-sidebar`}
      aria-busy={isBusy || undefined}
    >
      <div className={styles.sidebarBody}>{body}</div>
    </SidePanel>
  );
}

type RangeGroupProps = {
  label: string;
  minKey: 'energy_min' | 'power_min' | 'might_min' | 'price_min';
  maxKey: 'energy_max' | 'power_max' | 'might_max' | 'price_max';
  min: number | undefined;
  max: number | undefined;
  step?: number;
  /** Keeps the legend for assistive technology only (the sidebar heading shows it). */
  hideLegend?: boolean;
  onChange: (patch: Partial<CardListParams>) => void;
};

function RangeGroup({
  label,
  minKey,
  maxKey,
  min,
  max,
  step,
  hideLegend,
  onChange,
}: RangeGroupProps) {
  const { t } = useTranslation('cards');

  return (
    <fieldset className={styles.fieldset}>
      <legend className={hideLegend ? 'sr-only' : styles.legend}>{label}</legend>
      <div className={styles.range}>
        <Field label={t('catalog.facet.min')}>
          {(props) => (
            <DebouncedInput
              {...props}
              type="number"
              min={0}
              max={99}
              step={step}
              value={min === undefined ? '' : String(min)}
              delay={INPUT_DEBOUNCE_MS}
              onCommit={(next) => onChange({ [minKey]: next === '' ? undefined : Number(next) })}
            />
          )}
        </Field>
        <Field label={t('catalog.facet.max')}>
          {(props) => (
            <DebouncedInput
              {...props}
              type="number"
              min={0}
              max={99}
              step={step}
              value={max === undefined ? '' : String(max)}
              delay={INPUT_DEBOUNCE_MS}
              onCommit={(next) => onChange({ [maxKey]: next === '' ? undefined : Number(next) })}
            />
          )}
        </Field>
      </div>
    </fieldset>
  );
}
