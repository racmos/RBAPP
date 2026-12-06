/** F12-h S2: the draft legal pages are public, English only, accessible, and say they are drafts. */
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import { NAMESPACES } from '@/i18n/resources';
import { API, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';
import { LEGAL_CONTACT, LEGAL_DRAFT, LEGAL_LAST_UPDATED } from './legalConfig';

const LONG = { timeout: 10000 };
const DRAFT = 'Draft: not legal advice and not reviewed. Replace before go-live.';
const RIOT =
  'Rift Manager was created under Riot Games\' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.';

const requests: string[] = [];
const record = ({ request }: { request: Request }) => {
  requests.push(new URL(request.url).pathname);
};

beforeEach(() => {
  requests.length = 0;
  server.events.on('request:start', record);
});
afterEach(() => {
  server.events.removeListener('request:start', record);
});

async function open(path: string, name: string, width = 1280) {
  const app = await renderApp({ path, width });
  await screen.findByRole('heading', { level: 1, name }, LONG);
  return app;
}

const article = () => screen.getByRole('article');

describe('Legal pages: configuration (S2.2-S2.4)', () => {
  it('ships as a draft with the placeholder contact and the date of the drafts', () => {
    expect(LEGAL_DRAFT).toBe(true);
    expect(LEGAL_CONTACT).toBe('[contact e-mail to be set by the owner]');
    expect(LEGAL_LAST_UPDATED).toBe('2026-12-01');
  });

  it('registers the legal namespace', () => {
    expect(NAMESPACES).toContain('legal');
  });
});

describe('Legal pages are public (S2.1)', () => {
  it.each([
    ['/legal/privacy', 'Privacy notice'],
    ['/legal/terms', 'Terms of use'],
    ['/legal/about', 'About Rift Manager'],
  ])(
    '%s opens signed out, with no API call and no redirect',
    async (path, title) => {
      const { where } = await open(path, title);
      expect(where()).toBe(path);
      // `useDocumentTitle` sets the title in an effect: wait for it instead of reading it at once.
      await waitFor(() => expect(document.title).toBe(`${title} · Rift Manager`));
      expect(screen.getByText(DRAFT)).toBeVisible();
      expect(screen.getByText('Last updated: 1 Dec 2026')).toBeVisible();
      expect(requests.filter((url) => url.startsWith(API))).toEqual([]);
      // Outside the app shell: no topbar or bottom navigation.
      expect(screen.queryByRole('banner', { name: /topbar/i })).toBeNull();
      expect(screen.queryByRole('navigation', { name: 'Main' })).toBeNull();
    },
    20000,
  );

  it('opens the same page for a signed-in user', async () => {
    server.use(http.get(`${API}/auth/session`, () => signedInSession()));
    const { where } = await open('/legal/terms', 'Terms of use');
    expect(where()).toBe('/legal/terms');
    expect(screen.getByText(DRAFT)).toBeVisible();
  }, 20000);

  it('/legal opens the privacy notice', async () => {
    const { where } = await renderApp({ path: '/legal', width: 390 });
    await waitFor(() => expect(where()).toBe('/legal/privacy'), LONG);
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Privacy notice' }, LONG),
    ).toBeVisible();
  }, 20000);

  it('moves between the pages with the legal navigation and goes back to the app', async () => {
    const { where } = await open('/legal/privacy', 'Privacy notice', 390);
    const nav = screen.getByRole('navigation', { name: 'Legal pages' });
    expect(within(nav).getByRole('link', { name: 'Privacy notice' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    await userEvent.click(within(nav).getByRole('link', { name: 'Terms of use' }));
    await screen.findByRole('heading', { level: 1, name: 'Terms of use' }, LONG);
    expect(where()).toBe('/legal/terms');
    await userEvent.click(within(nav).getByRole('link', { name: 'About' }));
    await screen.findByRole('heading', { level: 1, name: 'About Rift Manager' }, LONG);
    expect(screen.getByRole('link', { name: 'Back to Rift Manager' })).toHaveAttribute(
      'href',
      '/riftbound/app',
    );
  }, 20000);
});

describe('Privacy notice content (S2.6)', () => {
  it('states the facts: data, cookies, logs, backups, third parties, rights, deletion, security', async () => {
    await open('/legal/privacy', 'Privacy notice');
    const text = article().textContent ?? '';
    for (const heading of [
      'Who runs Rift Manager',
      'What we store and why',
      'Cookies and browser storage',
      'Logs',
      'Backups',
      'Third parties',
      'Your rights and how to ask',
      'Deleting your account',
      'Security',
      'Children',
      'Changes to this notice',
    ]) {
      expect(screen.getByRole('heading', { level: 2, name: heading })).toBeVisible();
    }
    for (const fact of [
      'There is no self-service account deletion yet.',
      'kept for 30 days',
      'for 14 days, including your IP address',
      '7 daily, 4 weekly and 6 monthly copies',
      'No user data is sent to third parties.',
      'nothing about you is sent to Cardmarket',
      'The app does not send e-mails.',
      'No tracking, analytics or advertising cookies',
      'stored encrypted',
      '[Minimum age and parental consent: to be decided by the owner.]',
      LEGAL_CONTACT,
    ]) {
      expect(text).toContain(fact);
    }
  }, 20000);
});

describe('Terms and About content (S2.7)', () => {
  it('terms: hobby service, no payments, prices informative, the Riot disclaimer, no warranty', async () => {
    await open('/legal/terms', 'Terms of use');
    const text = article().textContent ?? '';
    for (const fact of [
      'personal, non-commercial hobby service',
      'There are no payments',
      'Prices are informative only.',
      'not affiliated with Cardmarket',
      RIOT,
      'without any warranty',
      'The administrator may block or remove accounts',
      '[Limitation of liability and governing law: to be decided by the owner.]',
      LEGAL_CONTACT,
    ]) {
      expect(text).toContain(fact);
    }
  }, 20000);

  it('about: the Riot disclaimer, Cardmarket and the font licences', async () => {
    await open('/legal/about', 'About Rift Manager');
    expect(article().textContent).toContain(RIOT);
    expect(screen.getByRole('link', { name: /Manrope/ })).toHaveAttribute(
      'href',
      '/riftbound/app/licenses/OFL-Manrope.txt',
    );
    expect(screen.getByRole('link', { name: /Space Grotesk/ })).toHaveAttribute(
      'href',
      '/riftbound/app/licenses/OFL-SpaceGrotesk.txt',
    );
  }, 20000);
});

describe('Legal pages accessibility (S2.11)', () => {
  it.each([
    ['/legal/privacy', 'Privacy notice', 390],
    ['/legal/terms', 'Terms of use', 1280],
    ['/legal/about', 'About Rift Manager', 390],
  ])(
    '%s has no axe violations at %i px',
    async (path, title, width) => {
      const { container } = await open(path, title, width);
      expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
      expect(screen.getByRole('main')).toBeVisible();
      expect(await axe(container)).toHaveNoViolations();
    },
    20000,
  );
});
