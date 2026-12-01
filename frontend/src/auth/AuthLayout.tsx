import { Outlet } from 'react-router';
import { Brand } from '@/components/ui/Brand';
import { LegalLinks } from '@/legal';
import styles from './AuthLayout.module.css';

/** Frame of the login and register screens: wordmark, one panel, the legal links (F12-h). */
export function AuthLayout() {
  return (
    <div className={styles.page}>
      <main className={styles.panel}>
        <Brand variant="wordmark" className={styles.brand} />
        <Outlet />
        <LegalLinks className={styles.legal} />
      </main>
    </div>
  );
}
