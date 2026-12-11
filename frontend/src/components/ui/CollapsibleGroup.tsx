import { useCallback, useId, useState, type ReactNode } from 'react';
import { readStorage, writeStorage } from '@/lib/storage';
import { Icon } from './Icon';
import styles from './CollapsibleGroup.module.css';

type CollapsibleGroupProps = {
  title: string;
  open: boolean;
  onToggle: () => void;
  /** Filters set inside the group: a collapsed group still shows that it is filtering. */
  activeCount?: number;
  /** Says `activeCount` to assistive technology ("2 active filters"); the badge is visual. */
  activeLabel?: string;
  /**
   * The content, shown while open. A function gets the id of the visible title, so a control
   * the title already names (a tri-state) can use it as its label instead of repeating it.
   */
  children: ReactNode | ((ids: { titleId: string }) => ReactNode);
};

/**
 * A filter group with a header that opens and closes it (the Cards filters, F2-i; shared with
 * the collection by owner feedback 2026-12-10 S12). The content is mounted only while open.
 */
export function CollapsibleGroup({
  title,
  open,
  onToggle,
  activeCount = 0,
  activeLabel,
  children,
}: CollapsibleGroupProps) {
  const contentId = useId();
  const titleId = useId();
  return (
    <div className={styles.collapsible}>
      <button
        type="button"
        className={styles.groupToggle}
        aria-expanded={open}
        aria-controls={contentId}
        onClick={onToggle}
      >
        <span className={styles.title}>
          <span id={titleId}>{title}</span>
          {activeCount > 0 && (
            <>
              <span className={styles.mark} aria-hidden="true" data-active-count="">
                {activeCount}
              </span>
              {/* the space keeps the name readable: "Domain (2 active filters)" */}
              {activeLabel && ' '}
              {activeLabel && <span className="sr-only">({activeLabel})</span>}
            </>
          )}
        </span>
        <Icon name="arrow" size={14} className={open ? styles.chevronOpen : styles.chevron} />
      </button>
      {open && (
        <div id={contentId} className={styles.groupContent}>
          {typeof children === 'function' ? children({ titleId }) : children}
        </div>
      )}
    </div>
  );
}

function readOpenGroups<T extends string>(key: string, ids: readonly T[]): T[] {
  try {
    const raw = readStorage(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return ids.filter((id) => parsed.includes(id));
  } catch {
    return [];
  }
}

/**
 * The open groups of a filter panel, remembered under `key`. Nothing stored (or an unreadable
 * value) = every group collapsed (owner feedback 2026-12-10 S12).
 */
export function useOpenGroups<T extends string>(
  key: string,
  ids: readonly T[],
): [T[], (id: T) => void] {
  const [open, setOpen] = useState<T[]>(() => readOpenGroups(key, ids));
  const toggle = useCallback(
    (id: T) => {
      setOpen((prev) => {
        const next = prev.includes(id) ? prev.filter((g) => g !== id) : [...prev, id];
        writeStorage(key, JSON.stringify(next));
        return next;
      });
    },
    [key],
  );
  return [open, toggle];
}
