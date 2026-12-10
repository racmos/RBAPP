import { useEffect, useState } from 'react';
import type { CardSummary } from '@/api/types';
import { BanStamp, type BanAnnounce } from './BanStamp';
import { CardArtPlaceholder } from './CardArtPlaceholder';
import styles from './CardImage.module.css';

type CardImageCard = Pick<
  CardSummary,
  'name' | 'image_src' | 'image_thumb_src' | 'domains' | 'type' | 'supertype' | 'energy' | 'might'
> &
  /** Present on `CardSummary` and `DeckCard`: the banned stamp (owner request 2026-12-10). */
  Partial<Pick<CardSummary, 'bans' | 'upcoming_bans'>>;

/** `landscape`: a battlefield, printed sideways (owner feedback 2026-12-10 S3). */
export type CardShape = 'portrait' | 'landscape';

type CardImageProps = {
  card: CardImageCard;
  size: 'thumb' | 'tile' | 'full';
  /** The box: 63:88 for every card (default), 88:63 for a battlefield. */
  shape?: CardShape;
  decorative?: boolean;
  priority?: boolean;
  className?: string;
  /** What the banned stamp reads out (`BanStamp`): `upcoming` where the page shows the bans in
   *  effect, `none` where it lists every ban. */
  banAnnounce?: BanAnnounce;
};

type LoadState =
  { kind: 'initial'; src: string } | { kind: 'full'; src: string } | { kind: 'placeholder' };

function initialState(card: CardImageCard, size: CardImageProps['size']): LoadState {
  const fullSrc = card.image_src;
  const thumbSrc = card.image_thumb_src ?? fullSrc;
  const src = size === 'full' ? fullSrc : thumbSrc;
  return src ? { kind: 'initial', src } : { kind: 'placeholder' };
}

export function CardImage({
  card,
  size,
  shape = 'portrait',
  decorative,
  priority,
  className,
  banAnnounce,
}: CardImageProps) {
  const [state, setState] = useState<LoadState>(() => initialState(card, size));

  // Reset the load state when the image identity changes.
  /* eslint-disable react-hooks/set-state-in-effect -- derived reset on prop change */
  useEffect(() => {
    setState(initialState(card, size));
  }, [card, size]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const stamp = <BanStamp bans={card.bans} upcoming={card.upcoming_bans} announce={banAnnounce} />;

  if (state.kind === 'placeholder') {
    return (
      <CardArtPlaceholder
        card={card}
        decorative={decorative}
        shape={shape}
        className={[styles.box, className].filter(Boolean).join(' ')}
      >
        {stamp}
      </CardArtPlaceholder>
    );
  }

  const handleError = () => {
    if (state.kind === 'initial' && card.image_src && state.src !== card.image_src) {
      setState({ kind: 'full', src: card.image_src });
    } else {
      setState({ kind: 'placeholder' });
    }
  };

  return (
    <div className={[styles.box, className].filter(Boolean).join(' ')} data-shape={shape}>
      <img
        src={state.src}
        alt={decorative ? '' : card.name}
        width={shape === 'landscape' ? 492 : 352}
        height={shape === 'landscape' ? 352 : 492}
        decoding="async"
        loading={priority ? 'eager' : 'lazy'}
        className={styles.image}
        onError={handleError}
      />
      {stamp}
    </div>
  );
}
