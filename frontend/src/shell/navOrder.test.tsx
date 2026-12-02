import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { describe, expect, it } from 'vitest';
import { API, adminSession, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';

/** Owner feedback 2026-12-02: Home, Cards, Decks, Collection, Products, Locations, Admin. */
const LONG = { timeout: 10000 };
const DESKTOP = 1280;
const PHONE = 600;

async function render(isAdmin: boolean, width: number) {
  server.use(http.get(`${API}/auth/session`, () => (isAdmin ? adminSession() : signedInSession())));
  await renderApp({ path: '/', width });
  await screen.findByRole('banner', {}, LONG);
}

const names = (container: HTMLElement) =>
  within(container)
    .getAllByRole('link')
    .map((link) => link.getAttribute('title') ?? link.textContent?.trim());

describe('navigation order (owner feedback 2026-12-02)', () => {
  it.each([
    [true, ['Home', 'Cards', 'Decks', 'Collection', 'Products', 'Locations', 'Admin']],
    [false, ['Home', 'Cards', 'Decks', 'Collection', 'Products', 'Locations']],
  ] as const)(
    'top bar for an admin (%s) reads %j',
    async (isAdmin, expected) => {
      await render(isAdmin, DESKTOP);
      const nav = await screen.findByRole('navigation', { name: 'Main navigation' }, LONG);
      expect(names(nav)).toEqual(expected);
    },
    20000,
  );

  it.each([
    [true, ['Cards', 'Decks', 'Collection', 'Products', 'Locations', 'Profile', 'Admin']],
    [false, ['Cards', 'Decks', 'Collection', 'Products', 'Locations', 'Profile']],
  ] as const)(
    'bottom navigation and More sheet for an admin (%s) end with %j',
    async (isAdmin, more) => {
      await render(isAdmin, PHONE);
      const nav = await screen.findByRole('navigation', { name: 'Main navigation' }, LONG);
      expect(names(nav)).toEqual(['Home', 'Cards', 'Decks', 'Collection']);
      await userEvent.click(within(nav).getByRole('button', { name: 'More' }));
      const sheet = await screen.findByRole('dialog', { name: 'More options' }, LONG);
      // The account section (Interface) comes first; the modules and Admin follow it.
      expect(names(sheet)).toEqual(['Interface', ...more]);
    },
    20000,
  );
});
