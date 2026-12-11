import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { CardSummary, GameMeta } from '@/api/types';
import { useOffline } from '@/auth';
import { CardBrowser, useGameMeta, useLocalCatalogParams } from '@/catalog';
import { Modal } from '@/components/ui/Modal';
import { down } from '@/lib/breakpoints';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { AddPanel } from './AddPanel';
import { AddSession } from './AddSession';
import { useLocationChoice } from './LocationField';
import { readChoices, writeChoices, type QuickAddChoices } from './quickAdd';
import { useQuickAdd } from './useQuickAdd';
import styles from './AddToCollectionDialog.module.css';

export type AddToCollectionDialogProps = {
  open: boolean;
  onClose: () => void;
  /** The card the dialog starts with (the card detail's "Add to collection", L2). */
  initialCard?: CardSummary | null;
  /** The game meta when the caller has it; else the dialog reads it. */
  meta?: Pick<GameMeta, 'conditions' | 'languages'>;
  /** Defaults to the app's offline state. */
  offline?: boolean;
};

/**
 * Adds cards to the collection (F3-g S7; owner feedback 2026-12-10 S11): a dialog as big as the
 * window that looks like the Cards page (search, filters, card tiles that choose the card) with
 * the "Add" panel beside the cards (below them on a phone). It stays open for the next card,
 * keeps the foil, quantity, condition, language, price and selling choices for the session and
 * lists what was added with an undo per row (S9). Mounted by the collection and the card detail.
 */
export function AddToCollectionDialog({
  open,
  onClose,
  initialCard = null,
  meta,
  offline,
}: AddToCollectionDialogProps) {
  const { t } = useTranslation('collection');
  const appOffline = useOffline();
  const isOffline = offline ?? appOffline;
  const gameMeta = useGameMeta();
  const narrow = useMediaQuery(down('md'));
  const [params, setParams] = useLocalCatalogParams(
    initialCard ? { q: initialCard.name } : undefined,
  );
  const [card, setCard] = useState<CardSummary | null>(initialCard);
  const [choices, setChoices] = useState<QuickAddChoices>(readChoices);
  const quick = useQuickAdd();

  useEffect(() => writeChoices(choices), [choices]);

  return (
    <Modal open={open} onClose={onClose} title={t('add.title')} size="full" fullScreenBelow="md">
      <AddDialogBody
        card={card}
        setCard={setCard}
        params={params}
        setParams={setParams}
        choices={choices}
        onChange={(patch) => setChoices((current) => ({ ...current, ...patch }))}
        meta={meta ?? gameMeta.data}
        offline={isOffline}
        narrow={narrow}
        quick={quick}
        onClose={onClose}
      />
    </Modal>
  );
}

type BodyProps = {
  card: CardSummary | null;
  setCard: (card: CardSummary | null) => void;
  params: ReturnType<typeof useLocalCatalogParams>[0];
  setParams: ReturnType<typeof useLocalCatalogParams>[1];
  choices: QuickAddChoices;
  onChange: (patch: Partial<QuickAddChoices>) => void;
  meta: Pick<GameMeta, 'conditions' | 'languages'> | undefined;
  offline: boolean;
  narrow: boolean;
  quick: ReturnType<typeof useQuickAdd>;
  onClose: () => void;
};

/**
 * What the open dialog shows. It mounts on every opening, so the location starts on the user's
 * default one each time (S11), while the dialog keeps the card, the filters and the session.
 */
function AddDialogBody({
  card,
  setCard,
  params,
  setParams,
  choices,
  onChange,
  meta,
  offline,
  narrow,
  quick,
  onClose,
}: BodyProps) {
  const location = useLocationChoice();
  const search = useRef<HTMLInputElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [focusAdd, setFocusAdd] = useState(0);

  // After Enter chose a card in the search, Enter again adds it.
  useEffect(() => {
    if (focusAdd > 0) addButton.current?.focus();
  }, [focusAdd]);

  const select = (chosen: CardSummary) => {
    setCard(chosen);
    // On a phone the panel is below the cards: bring it into view.
    if (narrow) panel.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
  };

  const submit = () => {
    if (!card || !location.selected || offline) return;
    quick.submit(card, choices, location.selected, () => {
      setCard(null);
      setParams({ q: undefined });
      search.current?.focus();
    });
  };

  return (
    <div className={styles.layout}>
      <CardBrowser
        className={styles.browser}
        params={params}
        setParams={setParams}
        selectedKey={card?.key ?? null}
        onSelect={select}
        onPick={(chosen) => {
          select(chosen);
          setFocusAdd((count) => count + 1);
        }}
        searchRef={search}
      />
      <div ref={panel} className={styles.panel}>
        <AddPanel
          card={card}
          choices={choices}
          onChange={onChange}
          meta={meta}
          location={location}
          offline={offline}
          pending={quick.pending}
          onSubmit={submit}
          onLeave={onClose}
          addRef={addButton}
        />
        <AddSession
          rows={quick.rows}
          undoing={quick.undoing}
          offline={offline}
          onUndo={quick.undo}
        />
      </div>
    </div>
  );
}
