import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardSummary, CollectionLineWithCard, StorageLocation } from '@/api/types';
import { pushToast } from '@/components/ui/toastStore';
import { translateError } from '@/i18n';
import { useMoveLineLocations } from '@/locations';
import { useAddLine, useDeleteLine, usePatchLine } from './queries';
import type { QuickAddChoices } from './quickAdd';

/** A line added while the dialog was in use; `created` is false when the copies were merged. */
export type SessionRow = {
  card: CardSummary;
  line: CollectionLineWithCard;
  qty: number;
  created: boolean;
};

const SESSION_ROWS = 10;

/**
 * Adds cards with the dialog's choices and keeps the "added in this session" list with an undo
 * per row (F3-g S7, owner feedback S9). The added copies go from unassigned into the chosen
 * location (F16-R4a); since feedback 2026-12-10 S11 a location is always chosen.
 */
export function useQuickAdd() {
  const { t, i18n } = useTranslation('collection');
  const { t: tErrors } = useTranslation('errors');
  const add = useAddLine();
  const remove = useDeleteLine();
  const patch = usePatchLine();
  const place = useMoveLineLocations();
  const [rows, setRows] = useState<SessionRow[]>([]);
  const [undoing, setUndoing] = useState<number | null>(null);

  /** If placing fails the card stays added, unassigned, and the toast says so. */
  const placeAdded = (lineId: number, qty: number, merged: boolean, location: StorageLocation) => {
    const { code } = location;
    place
      .mutateAsync({
        lineId,
        body: { from_location_id: null, to_location_id: location.id, qty },
      })
      .then(() =>
        pushToast({
          kind: 'success',
          message: t(merged ? 'add.mergedIn' : 'add.addedIn', { code }),
        }),
      )
      .catch((error) =>
        pushToast({
          kind: 'error',
          message: t('add.locationFailed', { reason: translateError(error, i18n) }),
        }),
      );
  };

  const submit = (
    card: CardSummary,
    choices: QuickAddChoices,
    location: StorageLocation,
    onAdded: () => void,
  ) => {
    if (add.isPending) return;
    if (choices.foil && !card.foilable) {
      pushToast({ kind: 'error', message: tErrors('code.foil_not_allowed') });
      return;
    }
    const { qty, foil } = choices;
    add.mutate(
      {
        set_id: card.set_id,
        card_id: card.card_id,
        foil,
        qty,
        condition: choices.condition,
        language: choices.language,
        purchase_price: choices.purchase_price,
        selling: choices.selling,
      },
      {
        onSuccess: ({ line, merged }) => {
          placeAdded(line.id, qty, merged, location);
          setRows((current) => {
            const known = current.find((row) => row.line.id === line.id);
            const row = known
              ? { ...known, line, qty: known.qty + qty }
              : { card, line, qty, created: !merged };
            return [row, ...current.filter((other) => other !== known)].slice(0, SESSION_ROWS);
          });
          onAdded();
        },
        onError: (error) => pushToast({ kind: 'error', message: translateError(error, i18n) }),
      },
    );
  };

  const putBack = (deleted: CollectionLineWithCard) =>
    add
      .mutateAsync({
        set_id: deleted.set_id,
        card_id: deleted.card_id,
        foil: deleted.foil,
        qty: deleted.qty,
        condition: deleted.condition,
        language: deleted.language,
        purchase_price: deleted.purchase_price,
        selling: deleted.selling,
        sell_qty: deleted.sell_qty,
        sell_price: deleted.sell_price,
      })
      .then(() => pushToast({ kind: 'success', message: t('line.restored') }))
      .catch((error) => pushToast({ kind: 'error', message: translateError(error, i18n) }));

  // A line this session created is deleted (and can be put back); copies merged into a line
  // that was already there are taken off it, guarded by the change time the add returned.
  const undo = (row: SessionRow) => {
    setUndoing(row.line.id);
    const done = row.created
      ? remove.mutateAsync(row.line.id).then(({ deleted }) =>
          pushToast({
            kind: 'success',
            message: t('add.undone'),
            duration: 8000,
            action: { label: t('line.undo'), onAction: () => void putBack(deleted) },
          }),
        )
      : patch
          .mutateAsync({
            id: row.line.id,
            body: { qty: row.line.qty - row.qty, if_updated_at: row.line.updated_at },
          })
          .then(() => pushToast({ kind: 'success', message: t('add.undone') }));
    done
      .then(() => setRows((current) => current.filter((other) => other !== row)))
      .catch((error) => pushToast({ kind: 'error', message: translateError(error, i18n) }))
      .finally(() => setUndoing(null));
  };

  return { submit, undo, rows, undoing, pending: add.isPending };
}
