import { useTranslation } from 'react-i18next';
import { Link, NavLink, Outlet } from 'react-router';
import { Brand } from '@/components/ui/Brand';
import { LEGAL_DRAFT } from './legalConfig';
import styles from './LegalLayout.module.css';

const PAGES = ['privacy', 'terms', 'about'] as const;

/**
 * Frame of the public legal pages (F12-h S2.1): outside the app shell, no route loader and no API
 * call, so anyone can read them signed in or not. The draft note follows `LEGAL_DRAFT`.
 */
export function LegalLayout() {
  const { t } = useTranslation('legal');
  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <Link to="/" className={styles.back}>
          {t('back')}
        </Link>
        <Brand variant="wordmark" className={styles.brand} />
      </header>
      <main className={styles.main}>
        <nav aria-label={t('navLabel')} className={styles.nav}>
          <ul className={styles.navList}>
            {PAGES.map((page) => (
              <li key={page}>
                <NavLink to={`/legal/${page}`} className={styles.navLink}>
                  {t(`nav.${page}`)}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        {LEGAL_DRAFT && (
          <p role="note" className={styles.draft}>
            {t('draft')}
          </p>
        )}
        <Outlet />
      </main>
    </div>
  );
}
