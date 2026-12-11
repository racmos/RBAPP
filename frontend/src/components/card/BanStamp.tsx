import { useTranslation } from 'react-i18next';
import type { CardBans, GameMode, UpcomingBans } from '@/api/types';
import { Icon } from '@/components/ui/Icon';
import { LOCALE, formatDate } from '@/lib/format';
import styles from './BanStamp.module.css';

export type BanStampProps = {
  /** The bans in effect (`CardSummary.bans`, `DeckCard.bans`). */
  bans?: CardBans | null;
  /** The upcoming bans, mode -> `YYYY-MM-DD` (`upcoming_bans`). */
  upcoming?: UpcomingBans | null;
  /** What the visually hidden text says: every ban (default), only the upcoming ones (the
   *  page already shows the bans in effect) or nothing (the page lists them all). */
  announce?: BanAnnounce;
};

export type BanAnnounce = 'all' | 'upcoming' | 'none';

const MODES: readonly GameMode[] = ['1v1', '2v2'];

/** "23 Nov": the day and month of a ban date, in UTC like every date of the app. */
const dayMonth = (iso: string) =>
  new Intl.DateTimeFormat(LOCALE, { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(
    new Date(iso),
  );

const listModes = (modes: readonly GameMode[]) =>
  new Intl.ListFormat(LOCALE, { type: 'conjunction' }).format(modes);

/**
 * The BANNED stamp drawn over a card image (owner request 2026-12-10, the look of the old
 * Scrapheap image): a strong shade rising from the bottom and a rounded stamp at the bottom
 * right. Red with the modes for a ban in effect; orange with its date for an upcoming one (a
 * card banned now in one mode and later in the other shows the red stamp, the upcoming mode is
 * only read out). The drawing is hidden from assistive technology and never takes a click; one
 * visually hidden sentence says it. Sized in container units of the card box (`cqw`).
 */
export function BanStamp({ bans, upcoming, announce = 'all' }: BanStampProps) {
  const { t } = useTranslation('cards');
  const active = MODES.filter((mode) => bans?.[mode]);
  const dates = new Map<string, GameMode[]>();
  for (const mode of MODES) {
    const since = upcoming?.[mode];
    if (since && !active.includes(mode)) dates.set(since, [...(dates.get(since) ?? []), mode]);
  }
  const later = [...dates.entries()].sort(([a], [b]) => a.localeCompare(b));
  if (active.length === 0 && later.length === 0) return null;

  const notes = later.map(([since, modes]) =>
    t('ban.stamp.upcoming', { modes: listModes(modes), date: formatDate(since) }),
  );
  const said =
    announce === 'none'
      ? []
      : announce === 'upcoming' || active.length === 0
        ? notes
        : [t('ban.full', { modes: listModes(active) }), ...notes];
  const label = said.join('. ');

  const tone = active.length > 0 ? 'banned' : 'upcoming';
  const [firstDate, firstModes] = later[0] ?? ['', []];
  const shown = active.length > 0 ? active : firstModes;
  const title =
    tone === 'banned'
      ? t('ban.stamp.banned')
      : t('ban.stamp.bannedFrom', { date: dayMonth(firstDate) });
  const short =
    tone === 'banned' ? t('ban.stamp.banned') : t('ban.stamp.from', { date: dayMonth(firstDate) });

  return (
    <div className={styles.root} data-ban-stamp="" data-tone={tone}>
      <span className={styles.art} aria-hidden="true">
        <span className={styles.shade} />
        <span className={styles.seal}>
          <Icon name="warning" className={styles.icon} />
          <span className={styles.text}>
            <span className={styles.title} data-slot="title">
              {title}
            </span>
            <span className={styles.short} data-slot="short">
              {short}
            </span>
            <span className={styles.modes} data-slot="modes">
              {shown.join(' · ')}
            </span>
          </span>
        </span>
      </span>
      {label && <span className="sr-only">{label}</span>}
    </div>
  );
}
