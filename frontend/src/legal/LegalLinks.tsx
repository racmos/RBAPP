import { useTranslation } from 'react-i18next';
import { Link } from 'react-router';
import styles from './LegalLinks.module.css';

const PAGES = ['privacy', 'terms', 'about'] as const;

/** The small "Legal" link row of the auth panel and the account area (F12-h S2.8). */
export function LegalLinks({ className }: { className?: string }) {
  const { t } = useTranslation('legal');
  return (
    <nav
      aria-label={t('linksLabel')}
      className={[styles.legal, className].filter(Boolean).join(' ')}
    >
      <ul className={styles.list}>
        {PAGES.map((page) => (
          <li key={page}>
            <Link to={`/legal/${page}`} className={styles.link}>
              {t(`links.${page}`)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
