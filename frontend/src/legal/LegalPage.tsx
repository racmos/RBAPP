import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useHref } from 'react-router';
import { useDocumentTitle } from '@/i18n';
import { formatDate } from '@/lib/format';
import { LEGAL_CONTACT, LEGAL_LAST_UPDATED } from './legalConfig';
import styles from './LegalPage.module.css';

type Block = Record<string, string>;
type Section = { title: string; text?: Block; list?: Block; after?: Block };
type Content = { title: string; intro: string; sections: Record<string, Section> };
type LegalPageId = 'privacy' | 'terms' | 'about';

/** Font licence files copied unchanged into `public/licenses/` (F12-h S1.4). */
const FONTS = [
  { name: 'Manrope', file: 'OFL-Manrope.txt' },
  { name: 'Space Grotesk', file: 'OFL-SpaceGrotesk.txt' },
];

const paragraphs = (block: Block | undefined) =>
  Object.entries(block ?? {}).map(([key, text]) => <p key={key}>{text}</p>);

/**
 * One legal page from the `legal` namespace (F12-h S2): title, the "Last updated" date, the
 * intro and its sections (paragraphs, an optional list, closing paragraphs), in catalog order.
 */
function LegalPage({ page, children }: { page: LegalPageId; children?: ReactNode }) {
  const { t } = useTranslation('legal');
  const content = t(page, { returnObjects: true, contact: LEGAL_CONTACT }) as unknown as Content;
  useDocumentTitle(content.title);
  return (
    <article className={styles.article}>
      <h1 className={styles.title}>{content.title}</h1>
      <p className={styles.updated}>{t('lastUpdated', { date: formatDate(LEGAL_LAST_UPDATED) })}</p>
      <p className={styles.intro}>{content.intro}</p>
      {Object.entries(content.sections).map(([id, section]) => (
        <section key={id} className={styles.section}>
          <h2 className={styles.heading}>{section.title}</h2>
          {paragraphs(section.text)}
          {section.list && (
            <ul className={styles.list}>
              {Object.entries(section.list).map(([key, text]) => (
                <li key={key}>{text}</li>
              ))}
            </ul>
          )}
          {paragraphs(section.after)}
        </section>
      ))}
      {children}
    </article>
  );
}

export function PrivacyPage() {
  return <LegalPage page="privacy" />;
}

export function TermsPage() {
  return <LegalPage page="terms" />;
}

/** A plain link (a real file of the build, not a route) to one font licence. */
function FontLicence({ name, file }: { name: string; file: string }) {
  const { t } = useTranslation('legal');
  return <a href={useHref(`/licenses/${file}`)}>{t('fontLicence', { font: name })}</a>;
}

export function AboutPage() {
  return (
    <LegalPage page="about">
      <ul className={styles.list}>
        {FONTS.map((font) => (
          <li key={font.file}>
            <FontLicence {...font} />
          </li>
        ))}
      </ul>
    </LegalPage>
  );
}
