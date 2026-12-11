import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import { API, failure, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';
import { cardList, champion, foilCommon, token } from '@/test/fixtures/cards';

const LONG = { timeout: 10000 };

function signedInApi() {
  server.use(http.get(`${API}/auth/session`, () => signedInSession()));
}

// Owner request 2026-12-10: banned cards carry the BANNED stamp on their image. The stamp is the
// only ban mark of a grid tile (no compact badge over the art), so it reads every ban.
function bannedListApi() {
  const banned = { ...champion, upcoming_bans: { '2v2': '2026-11-23' } };
  const upcoming = {
    ...foilCommon,
    bans: { '1v1': false, '2v2': false },
    upcoming_bans: { '1v1': '2026-11-23' },
  };
  server.use(
    http.get(`${API}/cards`, () =>
      HttpResponse.json({
        success: true,
        data: { items: [banned, upcoming, token] },
        meta: { ...cardList.meta, total: 3, pages: 1 },
      }),
    ),
  );
}

describe('CatalogPage banned stamp', () => {
  it('stamps the tiles of banned cards: red now, orange upcoming, read once', async () => {
    signedInApi();
    bannedListApi();
    await renderApp({ path: '/cards', width: 390 });
    const ayla = await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const wisp = screen.getByRole('link', { name: /Ember Wisp/ });
    const stamp = ayla.querySelector('[data-ban-stamp]')!;
    expect(stamp).toHaveAttribute('data-tone', 'banned');
    expect(stamp.querySelector('.sr-only')?.textContent).toBe(
      'Banned in 1v1. Banned in 2v2 from 23 Nov 2026',
    );
    // no compact ban badge over the art: every ban text of the tile is inside the stamp
    const banTexts = [...ayla.querySelectorAll('*')].filter(
      (el) => el.children.length === 0 && /1v1|2v2/.test(el.textContent ?? ''),
    );
    expect(banTexts.length).toBeGreaterThan(0);
    expect(banTexts.every((el) => stamp.contains(el))).toBe(true);
    expect(ayla).not.toHaveTextContent(/Banned in 1v1.*Banned in 1v1/);
    expect(wisp.querySelector('[data-ban-stamp]')).toHaveAttribute('data-tone', 'upcoming');
    const others = screen.getAllByRole('link').filter((link) => link !== ayla && link !== wisp);
    expect(others.some((link) => link.querySelector('[data-ban-stamp]'))).toBe(false);
  });
});

describe('CatalogPage (F2-h AC3, AC4, AC7)', () => {
  it('renders the catalog grid at 390 px', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    expect(await screen.findByRole('heading', { name: 'Cards' }, LONG)).toBeVisible();
    expect(await screen.findByRole('link', { name: /Ayla/ }, LONG)).toBeVisible();
    expect(screen.getByText('6 cards')).toBeVisible();
    expect(screen.queryByRole('link', { name: 'Classic version' })).not.toBeInTheDocument();
  });

  it('debounces the search input and uses replace', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const input = screen.getByPlaceholderText('Name, tag or number');
    await userEvent.type(input, 'aya');
    expect(where()).toBe('/cards');
    await waitFor(() => expect(where()).toBe('/cards?q=aya'), LONG);
    expect(screen.getByRole('link', { name: /Ayla/ })).toBeVisible();
  });

  it('keeps a letter typed while the URL catches up with the previous ones', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const input = screen.getByPlaceholderText('Name, tag or number');
    const user = userEvent.setup();
    await user.type(input, 'ay');
    // The previous letters are on their way to the URL: type the next one right then.
    await new Promise((resolve) => setTimeout(resolve, 450));
    await user.type(input, 'l');
    await waitFor(() => expect(where()).toBe('/cards?q=ayl'), LONG);
    await new Promise((resolve) => setTimeout(resolve, 700));
    expect(input).toHaveValue('ayl');
  }, 15000);

  it('still follows the URL when the search is changed from outside', async () => {
    signedInApi();
    const { router, where } = await renderApp({ path: '/cards?q=ayl', width: 390 });
    const input = await screen.findByPlaceholderText('Name, tag or number', {}, LONG);
    expect(input).toHaveValue('ayl');
    await router.navigate('/cards');
    await waitFor(() => expect(input).toHaveValue(''), LONG);
    expect(where()).toBe('/cards');
  }, 15000);

  it('opens the filter sheet and shows domain chips with counts', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    expect(await screen.findByRole('dialog', { name: 'Filters' }, LONG)).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Domain' }));
    expect(screen.getByRole('button', { name: 'Fury (3)' })).toBeVisible();
  });

  it('filters by domain and reflects in URL and active chips', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Filters' }));
    await screen.findByRole('dialog', { name: 'Filters' }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Domain' }));
    await userEvent.click(screen.getByRole('button', { name: 'Fury (3)' }));
    await waitFor(() => expect(where()).toBe('/cards?domain=Fury'), LONG);
    expect(await screen.findByRole('button', { name: 'Remove filter Fury' }, LONG)).toBeVisible();
  });

  it('clears all active filters', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards?domain=Fury', width: 390 });
    await screen.findByRole('button', { name: 'Remove filter Fury' }, LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }));
    await waitFor(() => expect(where()).toBe('/cards'), LONG);
  });

  it('changes sort and direction', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'name');
    await waitFor(() => expect(where()).toBe('/cards?sort=name'), LONG);
    await userEvent.click(screen.getByRole('button', { name: 'Descending order' }));
    await waitFor(() => expect(where()).toBe('/cards?sort=name&dir=desc'), LONG);
  });

  // Owner feedback 2026-12-10 S5: the List view is gone; Grid and Table stay.
  it('shows the grid with no List view at 390 px', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    expect(await screen.findByRole('list', { name: 'Results' }, LONG)).toHaveAttribute(
      'data-view',
      'grid',
    );
    expect(screen.getByRole('radio', { name: 'Grid' })).toBeChecked();
    expect(screen.queryByRole('radio', { name: 'List' })).toBeNull();
  });

  it('tile links keep the search string', async () => {
    signedInApi();
    await renderApp({ path: '/cards?domain=Fury', width: 390 });
    const link = await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(link).toHaveAttribute('href', '/riftbound/app/cards/OGN/79?domain=Fury');
  });

  // The router state changes before React commits the page (navigations render in a
  // transition), so the test waits for what the user sees, not only for `where()`. The
  // detail route is a lazy chunk loaded inside the test, hence a test timeout that fits the
  // LONG waits (the 5 s default does not, under load).
  it('at 390 px the detail replaces the catalog and back restores it', async () => {
    signedInApi();
    const { where, router } = await renderApp({ path: '/cards?domain=Fury', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('link', { name: /Ayla/ }));
    await waitFor(() => expect(where()).toBe('/cards/OGN/79?domain=Fury'), LONG);
    expect(await screen.findByRole('button', { name: 'Back' }, LONG)).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Cards' })).not.toBeInTheDocument();
    void router.navigate(-1);
    await waitFor(() => expect(where()).toBe('/cards?domain=Fury'), LONG);
    expect(await screen.findByRole('heading', { name: 'Cards' }, LONG)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument();
  }, 30000);

  it('at 1024 px the detail is a modal with close returning to /cards?...', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards?domain=Fury', width: 1024 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('link', { name: /Ayla/ }));
    const dialog = await screen.findByRole('dialog', undefined, LONG);
    expect(dialog).toBeVisible();
    expect(where()).toBe('/cards/OGN/79?domain=Fury');
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    await waitFor(() => expect(where()).toBe('/cards?domain=Fury'), LONG);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows an empty state when no cards match', async () => {
    signedInApi();
    server.use(
      http.get(`${API}/cards`, () =>
        HttpResponse.json({
          success: true,
          data: { items: [] },
          meta: { ...cardList.meta, total: 0, pages: 0 },
        }),
      ),
    );
    await renderApp({ path: '/cards?q=nothing', width: 390 });
    expect(await screen.findByText('No card matches the filters', {}, LONG)).toBeVisible();
  });

  it('shows an error state with retry', async () => {
    signedInApi();
    let failing = true;
    server.use(
      http.get(`${API}/cards`, () =>
        failing
          ? failure(500, { message: 'boom' })
          : HttpResponse.json({
              success: true,
              data: { items: cardList.items },
              meta: cardList.meta,
            }),
      ),
    );
    await renderApp({ path: '/cards', width: 390 });
    expect(await screen.findByRole('alert', {}, LONG)).toBeVisible();
    failing = false;
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('link', { name: /Ayla/ }, LONG)).toBeVisible();
  });

  it('is axe clean at 390 px', async () => {
    signedInApi();
    const { container } = await renderApp({ path: '/cards', width: 390 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(await axe(container)).toHaveNoViolations();
  });

  it('is axe clean at 1024 px with the modal open', async () => {
    signedInApi();
    const { container } = await renderApp({ path: '/cards/OGN/79', width: 1024 });
    await screen.findByRole('dialog', undefined, LONG);
    expect(await axe(container)).toHaveNoViolations();
  });
});
