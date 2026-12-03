import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import { listCardChecks } from '@/api/endpoints';
import { Badge } from '@/components/ui/Badge';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Pagination } from '@/components/ui/Pagination';
import { Select } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import styles from './RiotPage.module.css';

/** The label of a card check rule; a rule this build does not know keeps its name. */
export function useRuleLabel() {
  const { t } = useTranslation('admin');
  return (rule: string) =>
    t(`riot.rules.${rule}` as 'riot.rules.empty_type', { defaultValue: rule });
}

/** The admin card editor list searched by `SET-ID` (as the audit log links a card). */
export function cardEditorUrl(card: string): string {
  return `/admin/cards?${new URLSearchParams({ q: card }).toString()}`;
}

/** Card checks (F13-i G2): the sanity findings of the stored catalog, by rule and paged. */
export function CardChecks() {
  const { t } = useTranslation('admin');
  const { t: common } = useTranslation('common');
  const ruleLabel = useRuleLabel();
  const [rule, setRule] = useState('');
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ['admin', 'riot', 'checks', { rule, page }],
    queryFn: ({ signal }) => listCardChecks({ rule: rule || undefined, page }, signal),
    placeholderData: keepPreviousData,
  });

  let body;
  if (query.isPending) {
    body = <Skeleton label={t('riot.checks.title')} />;
  } else if (query.isError) {
    body = <ErrorState message={common('errorState.title')} onRetry={() => void query.refetch()} />;
  } else {
    const { items, meta } = query.data;
    const all = Object.values(meta.by_rule).reduce((sum, count) => sum + count, 0);
    body = (
      <>
        <label className={styles.filter}>
          {t('riot.checks.rule')}
          <Select
            aria-label={t('riot.checks.rule')}
            value={rule}
            onChange={(event) => {
              setRule(event.target.value);
              setPage(1);
            }}
          >
            <option value="">{t('riot.checks.allRules', { count: all })}</option>
            {meta.rules.map((name) => (
              <option key={name} value={name}>
                {t('riot.checks.ruleOption', {
                  label: ruleLabel(name),
                  count: meta.by_rule[name] ?? 0,
                })}
              </option>
            ))}
          </Select>
        </label>
        {meta.errors > 0 && (
          <p role="alert" className={styles.formError}>
            {t('riot.checks.errors', { count: meta.errors })}
          </p>
        )}
        {items.length === 0 ? (
          <EmptyState title={t('riot.checks.empty')} body={t('riot.checks.emptyBody')} />
        ) : (
          <ul className={styles.list}>
            {items.map((item) => (
              <li key={`${item.card}-${item.rule}`} className={styles.row}>
                <Badge tone="warning">{ruleLabel(item.rule)}</Badge>
                <Link to={cardEditorUrl(item.card)}>{item.card}</Link>
                {item.name && <span>{item.name}</span>}
                <span className={styles.message}>{item.message}</span>
              </li>
            ))}
          </ul>
        )}
        {meta.pages > 1 && <Pagination page={meta.page} pages={meta.pages} onChange={setPage} />}
      </>
    );
  }

  return (
    <section className={styles.section} aria-labelledby="riot-checks">
      <h2 id="riot-checks" className={styles.sectionTitle}>
        {t('riot.checks.title')}
      </h2>
      <p className={styles.hint}>{t('riot.checks.hint')}</p>
      {body}
    </section>
  );
}
