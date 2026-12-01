/** F12-h S2.8: the legal pages are linked from the auth screens and the account area. */
import { screen, within } from '@testing-library/react';
import { http } from 'msw';
import { describe, expect, it } from 'vitest';
import { API, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

const LONG = { timeout: 10000 };

function expectLegalNav() {
  const nav = screen.getByRole('navigation', { name: 'Legal' });
  expect(within(nav).getByRole('link', { name: 'Privacy' })).toHaveAttribute(
    'href',
    '/riftbound/app/legal/privacy',
  );
  expect(within(nav).getByRole('link', { name: 'Terms' })).toHaveAttribute(
    'href',
    '/riftbound/app/legal/terms',
  );
  expect(within(nav).getByRole('link', { name: 'About' })).toHaveAttribute(
    'href',
    '/riftbound/app/legal/about',
  );
}

describe('Legal links (S2.8)', () => {
  it('the sign-in screen links the legal pages', async () => {
    await renderApp({ path: '/login', width: 390 });
    await screen.findByRole('heading', { level: 1, name: 'Sign in' }, LONG);
    expectLegalNav();
  }, 20000);

  it('the sign-up form names the terms and the privacy notice', async () => {
    await renderApp({ path: '/register', width: 390 });
    await screen.findByLabelText('Username', {}, LONG);
    const agree = screen.getByText(/^By creating an account you agree to the/);
    expect(agree.textContent).toBe(
      'By creating an account you agree to the Terms of use and the Privacy notice.',
    );
    expect(within(agree).getByRole('link', { name: 'Terms of use' })).toHaveAttribute(
      'href',
      '/riftbound/app/legal/terms',
    );
    expect(within(agree).getByRole('link', { name: 'Privacy notice' })).toHaveAttribute(
      'href',
      '/riftbound/app/legal/privacy',
    );
    expectLegalNav();
  }, 20000);

  it.each([390, 1280])(
    'the account area links the legal pages at %i px',
    async (width) => {
      server.use(http.get(`${API}/auth/session`, () => signedInSession()));
      await renderApp({ path: '/account/interface', width });
      await screen.findByRole('heading', { level: 1 }, LONG);
      expectLegalNav();
    },
    20000,
  );
});
