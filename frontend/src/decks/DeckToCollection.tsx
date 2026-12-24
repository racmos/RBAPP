import { useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';
import type {
  DeckPrinting,
  DeckSectionZone,
  DeckToCollectionCopy,
  DeckToCollectionLine,
  DeckToCollectionPreview,
} from '@/api/types';
import { useOffline } from '@/auth';
import { useGameMeta } from '@/catalog';
import { LocationField, useLocationChoice } from '@/collection/LocationField';
import { OptionSelect } from '@/collection/OptionSelect';
import { CardImage, cardShape } from '@/components/card';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { ErrorState } from '@/components/ui/ErrorState';
import { Modal } from '@/components/ui/Modal';
import { Select } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { Switch } from '@/components/ui/Switch';
import { TableScroll } from '@/components/ui/TableScroll';
import { pushToast } from '@/components/ui/toastStore';
import { translateError, useEnumLabel } from '@/i18n';
import { up } from '@/lib/breakpoints';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { useDeckToCollection, useDeckToCollectionPreview } from './queries';
import styles from './DeckToCollection.module.css';

type Props = { deckId: number; open: boolean; onClose: () => void };

/** One copy of a deck line: the index of its printing in `line.printings`, and foil. */
type Copy = { printing: number; foil: boolean };
/** The copies of one deck line; `split` = shown one row per copy ("Choose per copy"). */
type LineChoice = { copies: Copy[]; split: boolean };
/** What one row of the dialog edits: some copies of a line (all of them, or one). */
type Unit = { indices: number[]; copy: Copy; n: number | null };

const lineId = (zone: DeckSectionZone, index: number) => `${zone}:${index}`;
const keyOf = (printing: DeckPrinting) => `${printing.set_id}-${printing.card_id}`;

/** Every copy starts as the deck's printing, not foil. */
function initialChoice(line: DeckToCollectionLine): LineChoice {
  const own = line.printings.findIndex((printing) => keyOf(printing) === line.card.key);
  const copy = { printing: Math.max(own, 0), foil: false };
  return { copies: Array.from({ length: line.qty }, () => ({ ...copy })), split: false };
}

/** The rows of a line: one for every copy once split, else one for all of them. */
function unitsOf(choice: LineChoice): Unit[] {
  if (choice.split)
    return choice.copies.map((copy, index) => ({ indices: [index], copy, n: index + 1 }));
  return [{ indices: choice.copies.map((_, index) => index), copy: choice.copies[0], n: null }];
}

/** The request copies: identical printing + foil added up, in the dialog order. */
function requestCopies(
  preview: DeckToCollectionPreview,
  marked: (zone: DeckSectionZone) => boolean,
  choiceOf: (zone: DeckSectionZone, index: number, line: DeckToCollectionLine) => LineChoice,
): DeckToCollectionCopy[] {
  const grouped = new Map<string, DeckToCollectionCopy>();
  for (const zone of preview.zones) {
    if (!marked(zone.zone)) continue;
    zone.lines.forEach((line, index) => {
      for (const copy of choiceOf(zone.zone, index, line).copies) {
        const printing = line.printings[copy.printing];
        const foil = copy.foil && printing.foilable;
        const key = `${keyOf(printing)}|${foil}`;
        const known = grouped.get(key);
        if (known) known.qty += 1;
        else grouped.set(key, { set: printing.set_id, id: printing.card_id, foil, qty: 1 });
      }
    });
  }
  return [...grouped.values()];
}

type RowProps = {
  line: DeckToCollectionLine;
  unit: Unit;
  canSplit: boolean;
  disabled: boolean;
  onChange: (copy: Copy) => void;
  onSplit: () => void;
};

function useRowText(line: DeckToCollectionLine, unit: Unit) {
  const { t } = useTranslation('decks');
  const { label: enumLabel } = useEnumLabel();
  const name =
    unit.n === null
      ? t('toCollection.rowGroup', { name: line.card.name, count: unit.indices.length })
      : t('toCollection.rowCopy', { name: line.card.name, n: unit.n });
  const option = (printing: DeckPrinting) =>
    t('toCollection.printingLabel', {
      set: printing.set_id,
      number: printing.card_id,
      rarity: enumLabel('rarity', printing.rarity),
    });
  return { name, option };
}

function Thumb({ line, printing }: { line: DeckToCollectionLine; printing: DeckPrinting }) {
  const card = {
    ...line.card,
    image_src: printing.image_src,
    rarity: printing.rarity,
    energy: null,
    might: null,
  };
  return (
    <CardImage
      key={keyOf(printing)}
      card={card}
      size="thumb"
      shape={cardShape(line.card)}
      decorative
      className={styles.thumb}
    />
  );
}

function PrintingSelect({
  line,
  unit,
  disabled,
  onChange,
}: Omit<RowProps, 'canSplit' | 'onSplit'>) {
  const { t } = useTranslation('decks');
  const { option } = useRowText(line, unit);
  return (
    <label className={styles.control}>
      <span className={styles.controlLabel}>{t('toCollection.printing')}</span>
      <Select
        value={unit.copy.printing}
        disabled={disabled || line.printings.length < 2}
        onChange={(event) => {
          const printing = Number(event.target.value);
          // A printing without a foil version cannot stay foil.
          onChange({ printing, foil: unit.copy.foil && line.printings[printing].foilable });
        }}
      >
        {line.printings.map((printing, index) => (
          <option key={keyOf(printing)} value={index}>
            {option(printing)}
          </option>
        ))}
      </Select>
    </label>
  );
}

function FoilControl({ line, unit, disabled, onChange }: Omit<RowProps, 'canSplit' | 'onSplit'>) {
  const { t } = useTranslation('decks');
  const printing = line.printings[unit.copy.printing];
  if (!printing.foilable) return <span className={styles.muted}>{t('toCollection.noFoil')}</span>;
  return (
    <Switch
      label={t('toCollection.foil')}
      checked={unit.copy.foil}
      disabled={disabled}
      onCheckedChange={(foil) => onChange({ ...unit.copy, foil })}
    />
  );
}

function SplitButton({ onSplit, disabled }: { onSplit: () => void; disabled: boolean }) {
  const { t } = useTranslation('decks');
  return (
    <Button variant="ghost" size="sm" disabled={disabled} onClick={onSplit}>
      {t('toCollection.perCopy')}
    </Button>
  );
}

/** A row below 860 px: a card with the thumbnail, the name and the controls. */
function CardRow(props: RowProps) {
  const { t } = useTranslation('decks');
  const { line, unit, canSplit, disabled, onSplit } = props;
  const { name } = useRowText(line, unit);
  return (
    <li className={styles.card}>
      <div role="group" aria-label={name} className={styles.cardInner}>
        <Thumb line={line} printing={line.printings[unit.copy.printing]} />
        <div className={styles.cardBody}>
          <p className={styles.name}>
            <span>{line.card.name}</span>
            <span className={styles.count}>
              {unit.n === null
                ? t('toCollection.times', { count: unit.indices.length })
                : t('toCollection.copyN', { n: unit.n })}
            </span>
          </p>
          <PrintingSelect {...props} />
          <div className={styles.cardActions}>
            <FoilControl {...props} />
            {canSplit && <SplitButton onSplit={onSplit} disabled={disabled} />}
          </div>
        </div>
      </div>
    </li>
  );
}

/** A row from 860 px: card, copies, printing, foil. */
function TableRow(props: RowProps) {
  const { t } = useTranslation('decks');
  const { line, unit, canSplit, disabled, onSplit } = props;
  const { name } = useRowText(line, unit);
  return (
    <tr aria-label={name}>
      <th scope="row">
        <div className={styles.cellCard}>
          <Thumb line={line} printing={line.printings[unit.copy.printing]} />
          <span className={styles.name}>{line.card.name}</span>
        </div>
      </th>
      <td>
        <div className={styles.cellCount}>
          {unit.n === null
            ? t('toCollection.times', { count: unit.indices.length })
            : t('toCollection.copyN', { n: unit.n })}
          {canSplit && <SplitButton onSplit={onSplit} disabled={disabled} />}
        </div>
      </td>
      <td>
        <PrintingSelect {...props} />
      </td>
      <td>
        <FoilControl {...props} />
      </td>
    </tr>
  );
}

function Form({
  deckId,
  preview,
  onClose,
}: {
  deckId: number;
  preview: DeckToCollectionPreview;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation('decks');
  const { t: tCollection } = useTranslation('collection');
  const { t: tCommon } = useTranslation('common');
  const navigate = useNavigate();
  const offline = useOffline();
  const meta = useGameMeta();
  const location = useLocationChoice();
  const send = useDeckToCollection(deckId);
  const wide = useMediaQuery(up('md'));
  const [zones, setZones] = useState<Partial<Record<DeckSectionZone, boolean>>>({});
  const [choices, setChoices] = useState<Record<string, LineChoice>>({});
  const [condition, setCondition] = useState(preview.defaults.condition);
  const [language, setLanguage] = useState(preview.defaults.language);
  const [error, setError] = useState<string | null>(null);

  const copiesOf = (zone: DeckSectionZone) =>
    preview.zones.find((item) => item.zone === zone)?.copies ?? 0;
  const marked = (zone: DeckSectionZone) => copiesOf(zone) > 0 && (zones[zone] ?? true);
  const choiceOf = (zone: DeckSectionZone, index: number, line: DeckToCollectionLine) =>
    choices[lineId(zone, index)] ?? initialChoice(line);
  const update = (
    zone: DeckSectionZone,
    index: number,
    line: DeckToCollectionLine,
    change: (choice: LineChoice) => LineChoice,
  ) =>
    setChoices((current) => ({
      ...current,
      [lineId(zone, index)]: change(current[lineId(zone, index)] ?? initialChoice(line)),
    }));

  const shown = preview.zones.filter((zone) => marked(zone.zone));
  const total = shown.reduce((sum, zone) => sum + zone.copies, 0);
  const disabled = offline || send.isPending;
  const canAdd = total > 0 && Boolean(location.selected) && !offline;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!canAdd || !location.selected) return;
    setError(null);
    send.mutate(
      {
        copies: requestCopies(preview, marked, choiceOf),
        condition,
        language,
        location_id: location.selected.id,
      },
      {
        onSuccess: (result) => {
          onClose();
          pushToast({
            kind: 'success',
            message: t('toCollection.result', {
              copies: t('toCollection.copies', { count: result.added.copies }),
              lines: t('toCollection.lines', { count: result.added.lines }),
              code: result.location.code,
            }),
            duration: 8000,
            action: {
              label: t('toCollection.openCollection'),
              onAction: () => void navigate('/collection'),
            },
          });
        },
        onError: (failure) => setError(translateError(failure, i18n)),
      },
    );
  };

  return (
    <form className={styles.form} onSubmit={submit} noValidate>
      {/* Cancel and Add stay at the top, in view while a long deck scrolls (owner 2026-12-24). */}
      <div className={styles.topBar} data-testid="to-collection-bar">
        <p className={styles.summary} aria-live="polite">
          {total > 0
            ? t('toCollection.summary', {
                copies: t('toCollection.copies', { count: total }),
                zones: t('toCollection.zonesCount', { count: shown.length }),
              })
            : t('toCollection.nothingChosen')}
        </p>
        <div className={styles.actions}>
          <Button variant="ghost" onClick={onClose}>
            {tCommon('actions.cancel')}
          </Button>
          <Button type="submit" pending={send.isPending} disabled={!canAdd}>
            {t('toCollection.add')}
          </Button>
        </div>
        {error && (
          <p role="alert" className={styles.error}>
            {error}
          </p>
        )}
      </div>
      <p className={styles.muted}>{t('toCollection.hint')}</p>
      <fieldset className={styles.zones}>
        <legend className={styles.legend}>{t('toCollection.zones')}</legend>
        {preview.zones.map((zone) => (
          <Checkbox
            key={zone.zone}
            label={t('toCollection.zoneOption', {
              zone: t(`section.${zone.zone}`),
              count: zone.copies,
            })}
            checked={marked(zone.zone)}
            disabled={zone.copies === 0 || disabled}
            onChange={(event) =>
              setZones((current) => ({ ...current, [zone.zone]: event.target.checked }))
            }
          />
        ))}
      </fieldset>

      <div className={styles.lines}>
        {shown.map((zone) => {
          const rows = zone.lines.flatMap((line, index) => {
            const choice = choiceOf(zone.zone, index, line);
            return unitsOf(choice).map((unit) => {
              const props: RowProps = {
                line,
                unit,
                canSplit: !choice.split && line.qty > 1,
                disabled,
                onChange: (copy) =>
                  update(zone.zone, index, line, (current) => ({
                    ...current,
                    copies: current.copies.map((item, at) =>
                      unit.indices.includes(at) ? copy : item,
                    ),
                  })),
                onSplit: () =>
                  update(zone.zone, index, line, (current) => ({ ...current, split: true })),
              };
              const key = `${lineId(zone.zone, index)}:${unit.n ?? 'all'}`;
              return wide ? <TableRow key={key} {...props} /> : <CardRow key={key} {...props} />;
            });
          });
          const title = t(`section.${zone.zone}`);
          return (
            <section key={zone.zone} aria-label={title} className={styles.section}>
              <h3 className={styles.sectionTitle}>{title}</h3>
              {wide ? (
                <TableScroll fit>
                  <table className={styles.table}>
                    <thead>
                      <tr>
                        <th scope="col">{t('toCollection.card')}</th>
                        <th scope="col">{t('toCollection.copiesHeader')}</th>
                        <th scope="col">{t('toCollection.printing')}</th>
                        <th scope="col">{t('toCollection.foil')}</th>
                      </tr>
                    </thead>
                    <tbody>{rows}</tbody>
                  </table>
                </TableScroll>
              ) : (
                <ul className={styles.cards}>{rows}</ul>
              )}
            </section>
          );
        })}
      </div>

      <div className={styles.values}>
        <OptionSelect
          kind="condition"
          required
          label={tCollection('line.condition')}
          value={condition}
          options={meta.data?.conditions ?? []}
          disabled={disabled}
          onChange={setCondition}
        />
        <OptionSelect
          kind="language"
          required
          label={tCollection('line.language')}
          value={language}
          options={meta.data?.languages ?? []}
          disabled={disabled}
          onChange={setLanguage}
        />
      </div>
      <LocationField choice={location} disabled={disabled} onLeave={onClose} />
    </form>
  );
}

function Body({ deckId, onClose }: { deckId: number; onClose: () => void }) {
  const { t } = useTranslation('decks');
  const preview = useDeckToCollectionPreview(deckId, true);
  if (preview.data) return <Form deckId={deckId} preview={preview.data} onClose={onClose} />;
  if (preview.isError)
    return <ErrorState message={t('toCollection.error')} onRetry={() => void preview.refetch()} />;
  return <Skeleton label={t('toCollection.loading')} lines={6} />;
}

/**
 * "Add deck to collection" (owner request 2026-12-24, S1-S5): the deck's copies per zone (one
 * checkbox each, every zone with cards marked), each copy on the deck's printing and not foil
 * unless the user picks another printing of the name or foil (commons and uncommons only); NM
 * and English, and the default location, preselected. One `POST /decks/:id/to-collection`, all
 * or nothing; an error stays in the dialog. The form mounts on open, so it starts afresh.
 */
export function DeckToCollection({ deckId, open, onClose }: Props) {
  const { t } = useTranslation('decks');
  return (
    <Modal open={open} onClose={onClose} title={t('toCollection.title')} size="lg">
      {open && <Body deckId={deckId} onClose={onClose} />}
    </Modal>
  );
}
