import { useCallback } from 'react';
import { useTranslation } from 'react-i18next';

type EnumKind = 'domain' | 'type' | 'supertype' | 'rarity' | 'mode' | 'condition' | 'language';

/** Translate game enumeration values; missing keys fall back to the raw value. */
export function useEnumLabel() {
  const { t } = useTranslation('enums');

  const label = useCallback(
    (kind: EnumKind, value: string | null | undefined): string => {
      // A catalog value can be empty (a token Riot has not described yet): no label, no crash.
      if (value == null) return '';
      const key = `${kind}.${value}`;
      // Typed resources reject dynamic keys; cast to string for runtime lookup.
      const translated = (t as (k: string) => string)(key);
      // The configured missing-key handler returns '' for missing keys.
      return translated === '' ? value : translated;
    },
    [t],
  );

  /** The base types of a card as written: both of a two-type card ("Unit Gear", 2026-12-02,
   * `CardSummary.types`), else the one `type`. */
  const typesLabel = useCallback(
    (type: string | null | undefined, types?: readonly string[]): string =>
      types && types.length > 1
        ? types.map((value) => label('type', value)).join(' ')
        : label('type', type),
    [label],
  );

  const typeLabel = useCallback(
    (
      supertype: string | null,
      type: string | null | undefined,
      types?: readonly string[],
    ): string => {
      const typeLabelValue = typesLabel(type, types);
      return supertype ? `${label('supertype', supertype)} ${typeLabelValue}` : typeLabelValue;
    },
    [label, typesLabel],
  );

  return { label, typeLabel, typesLabel };
}
