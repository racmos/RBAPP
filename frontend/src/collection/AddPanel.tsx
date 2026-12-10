import type { Ref } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardSummary, GameMeta } from '@/api/types';
import { CardImage, cardShape } from '@/components/card';
import { Button } from '@/components/ui/Button';
import { Switch } from '@/components/ui/Switch';
import { LocationField, type LocationChoice } from './LocationField';
import { MoneyField } from './MoneyField';
import { OptionSelect } from './OptionSelect';
import type { QuickAddChoices } from './quickAdd';
import { Stepper } from './Stepper';
import styles from './AddToCollectionDialog.module.css';

type AddPanelProps = {
  card: CardSummary | null;
  choices: QuickAddChoices;
  onChange: (patch: Partial<QuickAddChoices>) => void;
  meta: Pick<GameMeta, 'conditions' | 'languages'> | undefined;
  location: LocationChoice;
  offline: boolean;
  pending: boolean;
  onSubmit: () => void;
  /** The "Create a location" link leaves the dialog. */
  onLeave: () => void;
  addRef?: Ref<HTMLButtonElement>;
};

/**
 * The "Add" panel of the dialog (feedback 2026-12-10 S11): the chosen card and what it is added
 * with. Condition and language are required (NM and English first), and so is the location.
 */
export function AddPanel({
  card,
  choices,
  onChange,
  meta,
  location,
  offline,
  pending,
  onSubmit,
  onLeave,
  addRef,
}: AddPanelProps) {
  const { t } = useTranslation('collection');
  const { t: tCommon } = useTranslation('common');
  const canAdd = Boolean(card) && Boolean(location.selected) && !offline;

  return (
    <form
      className={styles.form}
      aria-label={t('add.panel')}
      onSubmit={(event) => {
        event.preventDefault();
        if (canAdd) onSubmit();
      }}
    >
      {offline && <p className={styles.hint}>{tCommon('offline.editDisabled')}</p>}
      <div className={styles.chosenCard}>
        {card && (
          <CardImage
            key={card.key}
            card={card}
            size="thumb"
            shape={cardShape(card)}
            decorative
            className={styles.chosenThumb}
          />
        )}
        <div className={styles.chosenText}>
          <p className={styles.chosen} aria-live="polite">
            {card ? t('add.chosen', { name: card.name }) : t('add.chooseFirst')}
          </p>
          {card && <p className={styles.chosenId}>{`${card.set_id} · #${card.card_id}`}</p>}
        </div>
      </div>
      <Switch
        label={t('add.foil')}
        checked={choices.foil}
        disabled={offline}
        onCheckedChange={(foil) => onChange({ foil })}
      />
      {card && !card.foilable && <p className={styles.hint}>{t('add.foilNotAvailable')}</p>}
      <div className={styles.choices}>
        <Stepper
          label={t('line.qty')}
          value={choices.qty}
          min={1}
          max={9999}
          disabled={offline}
          onCommit={(qty) => onChange({ qty })}
        />
        <OptionSelect
          kind="condition"
          required
          label={t('line.condition')}
          value={choices.condition}
          options={meta?.conditions ?? []}
          disabled={offline}
          onChange={(condition) => onChange({ condition })}
        />
        <OptionSelect
          kind="language"
          required
          label={t('line.language')}
          value={choices.language}
          options={meta?.languages ?? []}
          disabled={offline}
          onChange={(language) => onChange({ language })}
        />
        <MoneyField
          label={t('line.purchasePrice')}
          value={choices.purchase_price}
          disabled={offline}
          onCommit={(purchase_price) => onChange({ purchase_price })}
        />
      </div>
      <Switch
        label={t('line.selling')}
        checked={choices.selling}
        disabled={offline}
        onCheckedChange={(selling) => onChange({ selling })}
      />
      <LocationField choice={location} disabled={offline} onLeave={onLeave} />
      <p className={styles.hint}>{t('add.enterHint')}</p>
      <Button ref={addRef} type="submit" block pending={pending} disabled={!canAdd}>
        {t('add.submit')}
      </Button>
    </form>
  );
}
