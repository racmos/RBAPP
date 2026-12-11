import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { StorageLocation } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Field } from '@/components/ui/Field';
import { Select } from '@/components/ui/Select';
import { pushToast } from '@/components/ui/toastStore';
import { translateError } from '@/i18n';
import { useLocationLabel, useLocations, useSetDefaultLocation } from '@/locations';
import styles from './AddToCollectionDialog.module.css';

export type LocationChoice = {
  /** `none`: no location yet; `locked`: every location is locked; then nothing can be added. */
  status: 'loading' | 'error' | 'none' | 'locked' | 'ready';
  items: StorageLocation[];
  /** Where the next copies go: the one chosen, else the default one, else the first free one. */
  selected: StorageLocation | null;
  select: (id: number) => void;
};

/**
 * The location of the add dialog (feedback 2026-12-10 S11, L2): required; it opens on the
 * user's default location and another free one can be chosen. Locked locations are listed but
 * cannot be chosen (F16-R4a).
 */
export function useLocationChoice(): LocationChoice {
  const locations = useLocations();
  const [picked, setPicked] = useState<number | null>(null);
  const items = locations.data?.items ?? [];
  const free = items.filter((item) => !item.locked);
  const selected =
    free.find((item) => item.id === picked) ??
    free.find((item) => item.is_default) ??
    free[0] ??
    null;

  let status: LocationChoice['status'] = 'ready';
  if (!locations.data) status = locations.isError ? 'error' : 'loading';
  else if (items.length === 0) status = 'none';
  else if (free.length === 0) status = 'locked';

  return { status, items, selected, select: setPicked };
}

type LocationFieldProps = {
  choice: LocationChoice;
  disabled: boolean;
  /** The "Create a location" link leaves the dialog. */
  onLeave: () => void;
};

/** The location select, the default mark and "Mark as default"; or why nothing can be added. */
export function LocationField({ choice, disabled, onLeave }: LocationFieldProps) {
  const { t, i18n } = useTranslation('collection');
  const locationLabel = useLocationLabel();
  const setDefault = useSetDefaultLocation();
  const { status, items, selected } = choice;

  if (status === 'none') {
    return (
      <div className={styles.locationProblem} role="alert">
        <p className={styles.problemText}>{t('add.noLocations')}</p>
        <Link to="/locations" className={styles.problemLink} onClick={onLeave}>
          {t('add.createLocation')}
        </Link>
      </div>
    );
  }
  if (status === 'locked' || status === 'error') {
    return (
      <p className={styles.locationProblem} role="alert">
        {t(status === 'locked' ? 'add.allLocked' : 'add.locationsError')}
      </p>
    );
  }

  const markDefault = (location: StorageLocation) =>
    setDefault
      .mutateAsync(location.id)
      .then(() =>
        pushToast({ kind: 'success', message: t('add.markedDefault', { code: location.code }) }),
      )
      .catch((error) =>
        pushToast({
          kind: 'error',
          message: t('add.markDefaultFailed', { reason: translateError(error, i18n) }),
        }),
      );

  return (
    <div className={styles.location}>
      <Field label={t('add.location')} required>
        {(control) => (
          <Select
            {...control}
            value={selected ? String(selected.id) : ''}
            disabled={disabled || status === 'loading'}
            onChange={(event) => choice.select(Number(event.target.value))}
          >
            {items.map((item) => (
              <option key={item.id} value={item.id} disabled={item.locked}>
                {item.is_default
                  ? `${locationLabel(item)} · ${t('add.defaultTag')}`
                  : locationLabel(item)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {selected?.is_default ? (
        <Badge tone="accent">{t('add.isDefault')}</Badge>
      ) : (
        selected && (
          <Button
            variant="ghost"
            size="sm"
            disabled={disabled}
            pending={setDefault.isPending}
            onClick={() => void markDefault(selected)}
          >
            {t('add.markDefault')}
          </Button>
        )
      )}
    </div>
  );
}
