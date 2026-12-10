import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import { API, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { cardList } from '@/test/fixtures/cards';
import { renderApp } from '@/test/renderApp';
import { expectCollapsible } from '@/test/sidePanel';

const LONG = { timeout: 10000 };

function signedInApi() {
  server.use(http.get(`${API}/auth/session`, () => signedInSession()));
}

describe('CatalogPage desktop (F2-i S2, S3)', () => {
  it('shows the two-column layout at 1280 px and hides the sheet filter button', async () => {
    signedInApi();
    const { container } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(container.querySelector('[data-testid="catalog-sidebar"]')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Filters' })).not.toBeInTheDocument();
    expect(screen.getByTestId('catalog-sidebar')).toHaveTextContent('Set');
  });

  it('shows the count in the toolbar and the page-size selector', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(
      screen.getAllByText('6 cards').some((el) => el.closest('form, [class*="toolbar"]')),
    ).toBe(true);
    // owner feedback 2026-12-10 S4: 50, 100 or 200, 50 by default
    const perPage = screen.getByLabelText('Per page');
    expect(perPage).toHaveValue('50');
    expect(
      within(perPage)
        .getAllByRole('option')
        .map((option) => option.textContent),
    ).toEqual(['50', '100', '200']);
  });

  it('changes per_page to 100 and resets the page to 1', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards?page=2', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.selectOptions(await screen.findByLabelText('Per page'), '100');
    await waitFor(() => expect(where()).toBe('/cards?per_page=100'), LONG);
  });

  it('an old page size in the URL opens with 50', async () => {
    signedInApi();
    await renderApp({ path: '/cards?per_page=96', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByLabelText('Per page')).toHaveValue('50');
  });

  it('keeps a change that the page has not rendered yet (L6)', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const perPage = screen.getByLabelText('Per page');
    const dir = screen.getByRole('button', { name: 'Descending order' });
    // the router applies a navigation in a transition: the second change comes before the render
    act(() => {
      fireEvent.change(perPage, { target: { value: '100' } });
      fireEvent.click(dir);
    });
    await waitFor(() => expect(where()).toBe('/cards?dir=desc&per_page=100'), LONG);
  }, 20000);

  it('switches to table view and persists it in localStorage', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('radio', { name: 'Table' }));
    expect(await screen.findByRole('table', {}, LONG)).toBeVisible();
    expect(window.localStorage.getItem('rb_cards_view')).toBe('table');
  });

  it('is axe clean at 1280 px in grid view', async () => {
    signedInApi();
    const { container } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(await axe(container)).toHaveNoViolations();
  });

  // Owner feedback 2026-12-10 S1: no preview panel, even with no results.
  it('shows the empty state and no preview when there are no results at 1680 px', async () => {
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
    await renderApp({ path: '/cards', width: 1680 });
    expect(await screen.findByText('No card matches the filters', {}, LONG)).toBeVisible();
    expect(screen.queryByRole('complementary', { name: 'Preview' })).toBeNull();
  });

  it('dims the sidebar counts only after 300 ms in flight', async () => {
    signedInApi();
    server.use(
      http.get(`${API}/cards`, async () => {
        await new Promise((resolve) => setTimeout(resolve, 800));
        return HttpResponse.json({
          success: true,
          data: { items: cardList.items },
          meta: cardList.meta,
        });
      }),
    );
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const sidebar = screen.getByTestId('catalog-sidebar');
    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'price');
    expect(sidebar).not.toHaveAttribute('aria-busy');
    await waitFor(() => expect(sidebar).toHaveAttribute('aria-busy', 'true'), LONG);
  });

  it('is axe clean at 1280 px in table view', async () => {
    window.localStorage.setItem('rb_cards_view', 'table');
    signedInApi();
    const { container } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('table', {}, LONG);
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe('CatalogPage side panels (owner feedback S23)', () => {
  it('folds the filter sidebar away and remembers it', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await expectCollapsible(
      screen.getByTestId('catalog-sidebar'),
      { hide: 'Hide filters', show: 'Show filters' },
      'rb_panel_cards-filters_v1',
    );
  });

  it('opens with the sidebar folded when it was left folded', async () => {
    localStorage.setItem('rb_panel_cards-filters_v1', 'collapsed');
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByRole('button', { name: 'Show filters' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    expect(screen.getByTestId('catalog-sidebar')).toHaveAttribute('data-collapsed');
  });

  // Owner feedback 2026-12-10 S1: the preview and its arrow are gone; the filters still fold.
  it('has only the filters toggle at 1700 px, no preview toggle', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1700 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByRole('button', { name: 'Hide filters' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Hide preview' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Show preview' })).toBeNull();
  });
});
