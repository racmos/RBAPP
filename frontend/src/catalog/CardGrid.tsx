import { useId, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import type { CardSummary } from '@/api/types';
import {
  BanBadge,
  CardHoverZoom,
  CardImage,
  DomainPips,
  PriceTag,
  cardShape,
} from '@/components/card';
import { Skeleton } from '@/components/ui/Skeleton';
import styles from './CardGrid.module.css';

/**
 * What a tile does: open the card detail (the Cards page, S1) or choose the card (the add to
 * collection dialog, feedback 2026-12-10 S11).
 */
export type CardTileAction =
  | { kind: 'link'; search: string; onBeforeNavigate: () => void }
  | { kind: 'select'; selectedKey: string | null; onSelect: (card: CardSummary) => void };

export type CardGridProps = {
  items: CardSummary[];
  /** Accessible name of the list of cards. */
  label: string;
  action: CardTileAction;
  /** Cards per row (from 860 px); `undefined` lets the grid fill the width by itself. */
  columns?: number;
};

/** A battlefield is printed sideways: a landscape box, and a section of its own (S3, L2). */
function isBattlefield(card: CardSummary): boolean {
  return cardShape(card) === 'landscape';
}

/**
 * The card tiles of the Cards page and of the add dialog: every image in the same 63:88 box,
 * the battlefields in landscape boxes in their own section at the bottom (S3, L2).
 */
export function CardGrid({ items, label, action, columns }: CardGridProps) {
  const { t } = useTranslation('cards');
  const headingId = useId();
  const cards = items.filter((card) => !isBattlefield(card));
  const battlefields = items.filter(isBattlefield);
  // A landscape card is about as wide as 88/63 portrait cards.
  const landscapeColumns =
    columns === undefined ? undefined : Math.max(1, Math.round((columns * 63) / 88));
  const template = (count: number | undefined) =>
    count === undefined ? undefined : { gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))` };

  const tiles = (list: CardSummary[]) =>
    list.map((card) => (
      <li key={card.key}>
        <CardTile card={card} action={action} />
      </li>
    ));

  return (
    <>
      {cards.length > 0 && (
        <ul className={styles.grid} aria-label={label} data-view="grid" style={template(columns)}>
          {tiles(cards)}
        </ul>
      )}
      {battlefields.length > 0 && (
        <section className={styles.battlefields} aria-labelledby={headingId}>
          <h3 id={headingId} className={styles.sectionTitle}>
            {t('catalog.battlefields')}
          </h3>
          <ul className={styles.grid} data-shape="landscape" style={template(landscapeColumns)}>
            {tiles(battlefields)}
          </ul>
        </section>
      )}
    </>
  );
}

/** A link to the card detail (S1) or a toggle that chooses it; hovering the image zooms (S2). */
function CardTile({ card, action }: { card: CardSummary; action: CardTileAction }) {
  const { t } = useTranslation('cards');
  const shape = cardShape(card);
  const body: ReactNode = (
    <>
      <CardHoverZoom card={card} shape={shape} className={styles.tileImage}>
        <CardImage card={card} size="tile" shape={shape} decorative />
        {card.owned.total > 0 && (
          <span className={styles.ownedBadge} aria-hidden="true">
            ×{card.owned.total}
          </span>
        )}
        {card.owned.total > 0 && (
          <span className="sr-only">{t('catalog.owned', { count: card.owned.total })}</span>
        )}
        <span className={styles.banBadge}>
          <BanBadge bans={card.bans} variant="compact" />
        </span>
      </CardHoverZoom>
      <span className={styles.tileName}>{card.name}</span>
      <span className={styles.tileId}>
        {card.set_id} · #{card.card_id}
      </span>
      <span className={styles.tileFooter}>
        <DomainPips domains={card.domains} size={16} />
        <PriceTag price={card.price} size="sm" />
      </span>
    </>
  );

  if (action.kind === 'select') {
    const selected = action.selectedKey === card.key;
    return (
      <button
        type="button"
        className={styles.tile}
        aria-pressed={selected}
        data-selected={selected || undefined}
        onClick={() => action.onSelect(card)}
      >
        {body}
      </button>
    );
  }

  return (
    <Link
      className={styles.tile}
      to={{ pathname: `/cards/${card.set_id}/${card.card_id}`, search: action.search }}
      onClick={action.onBeforeNavigate}
    >
      {body}
    </Link>
  );
}

export function CardGridSkeleton() {
  return (
    <ul className={styles.grid}>
      {Array.from({ length: 12 }).map((_, index) => (
        <li key={index} className={styles.skeletonTile}>
          <Skeleton label="" lines={3} />
        </li>
      ))}
    </ul>
  );
}
