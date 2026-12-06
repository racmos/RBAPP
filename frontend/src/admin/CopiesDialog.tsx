import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { applyAdminCardCopies, type AdminCard, type AdminCardCopiesResult } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { Modal } from '@/components/ui/Modal';
import { translateError } from '@/i18n';
import { copyKey, type CopyChange, type CopyOffer } from './copyOffers';
import { FormAlert } from './FormAlert';
import styles from './CopiesDialog.module.css';

type CopiesDialogProps = {
  /** The base card as saved. */
  base: AdminCard;
  /** The copies that still hold the old value, with the changes that apply to each. */
  offers: CopyOffer[];
  /** Done: `result` after an apply, null for "Not now". The parent closes the dialog. */
  onDone: (result: AdminCardCopiesResult | null) => void;
};

/**
 * F13-i G5: "Apply the same change to N copies?" after a fix of a base card. Every copy is
 * pre-checked; the apply goes through `POST /admin/cards/<set>/<id>/copies/apply` and a failure
 * keeps the dialog open with the error.
 */
export function CopiesDialog({ base, offers, onDone }: CopiesDialogProps) {
  const { t, i18n } = useTranslation('admin');
  const [selected, setSelected] = useState<ReadonlySet<string>>(
    () => new Set(offers.map((offer) => copyKey(offer.copy))),
  );
  const [error, setError] = useState<string | null>(null);

  const changes: CopyChange[] = [];
  for (const offer of offers) {
    for (const change of offer.changes) {
      if (!changes.some((one) => one.field === change.field)) changes.push(change);
    }
  }

  const apply = useMutation({
    mutationFn: () =>
      applyAdminCardCopies(base.set_id, base.card_id, {
        changes: changes.map((change) => ({
          field: change.field,
          old: change.old,
          new: change.new,
        })),
        copies: offers
          .filter((offer) => selected.has(copyKey(offer.copy)))
          .map((offer) => ({ set_id: offer.copy.set_id, card_id: offer.copy.card_id })),
      }),
    onSuccess: (result) => {
      setError(null);
      onDone(result);
    },
    onError: (failure: unknown) => setError(translateError(failure, i18n)),
  });

  const show = (value: string | number | null) =>
    value === null || value === '' ? t('cards.copies.empty') : String(value);

  const toggle = (key: string, checked: boolean) =>
    setSelected((current) => {
      const next = new Set(current);
      if (checked) next.add(key);
      else next.delete(key);
      return next;
    });

  return (
    <Modal
      open
      title={t('cards.copies.title', { count: offers.length })}
      onClose={() => {
        if (!apply.isPending) onDone(null);
      }}
      dismissOnBackdrop={false}
    >
      <div className={styles.body}>
        <p className={styles.intro}>{t('cards.copies.intro')}</p>
        <ul className={styles.list} aria-label={t('cards.copies.list')}>
          {offers.map((offer) => {
            const key = copyKey(offer.copy);
            return (
              <li key={key} className={styles.item}>
                <Checkbox
                  label={t('cards.copies.copy', { key, name: offer.copy.name })}
                  checked={selected.has(key)}
                  disabled={apply.isPending}
                  onChange={(event) => toggle(key, event.target.checked)}
                />
                <ul className={styles.changes}>
                  {offer.changes.map((change) => (
                    <li key={change.field}>
                      {t('cards.copies.change', {
                        field: t(`cards.fields.${change.field}` as 'cards.fields.domain'),
                        old: show(change.old),
                        new: show(change.new),
                      })}
                    </li>
                  ))}
                </ul>
              </li>
            );
          })}
        </ul>
        {error && <FormAlert message={error} />}
        <div className={styles.actions}>
          <Button variant="ghost" disabled={apply.isPending} onClick={() => onDone(null)}>
            {t('cards.copies.notNow')}
          </Button>
          <Button disabled={selected.size === 0 || apply.isPending} onClick={() => apply.mutate()}>
            {t('cards.copies.apply')}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
