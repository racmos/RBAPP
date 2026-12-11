import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/Button';
import type { SessionRow } from './useQuickAdd';
import styles from './AddToCollectionDialog.module.css';

type AddSessionProps = {
  rows: SessionRow[];
  undoing: number | null;
  offline: boolean;
  onUndo: (row: SessionRow) => void;
};

/** What was added while the dialog was in use, newest first, each with an undo (S9). */
export function AddSession({ rows, undoing, offline, onUndo }: AddSessionProps) {
  const { t } = useTranslation('collection');
  const title = useId();
  if (rows.length === 0) return null;
  return (
    <section className={styles.session} aria-labelledby={title}>
      <h3 id={title} className={styles.sessionTitle}>
        {t('add.session')}
      </h3>
      <ul className={styles.rows} aria-labelledby={title}>
        {rows.map((row) => (
          <li key={row.line.id} className={styles.row}>
            <span className={styles.rowBody}>
              <span className={styles.rowName}>{row.card.name}</span>
              <span className={styles.rowMeta}>
                {`${row.card.set_id} #${row.card.card_id}`}
                {row.line.foil && ` · ${t('add.foil')}`}
                {` · ${t('add.copies', { count: row.qty })}`}
              </span>
            </span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-label={t('add.undoRow', { name: row.card.name })}
              disabled={offline || undoing !== null}
              pending={undoing === row.line.id}
              onClick={() => onUndo(row)}
            >
              {t('line.undo')}
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
}
