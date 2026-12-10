// Owner feedback 2026-12-10 (Prueba A) on the Cards page: S1, S2, S3, S5, S6, S7.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HttpResponse, http } from 'msw';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { axe } from 'vitest-axe';
import type { CardSummary } from '@/api/types';
import { SRC_DIR, readCss, rules } from '@/test/css';
import { cardList, champion, foilCommon } from '@/test/fixtures/cards';
import { API, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';
import { setHover } from '@/test/viewport';

const LONG = { timeout: 10000 };

const battlefield: CardSummary = {
  ...foilCommon,
  card_id: '300',
  key: 'OGN-300',
  number: '300',
  name: 'Altar of Blood',
  type: 'Battlefield',
  supertype: null,
  type_raw: 'Battlefield',
  types: ['Battlefield'],
};

function signedInApi(items: CardSummary[] = cardList.items) {
  server.use(
    http.get(`${API}/auth/session`, () => signedInSession()),
    http.get(`${API}/cards`, () =>
      HttpResponse.json({
        success: true,
        data: { items },
        meta: { ...cardList.meta, per_page: 50, total: items.length, pages: 1 },
      }),
    ),
  );
}

describe('Cards page without the preview panel (S1)', () => {
  it('has no preview, no "Open full card" and no preview toggle at 1700 px', async () => {
    signedInApi();
    await renderApp({ path: '/cards?selected=OGN-12', width: 1700 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.queryByRole('complementary', { name: 'Preview' })).toBeNull();
    expect(screen.queryByText('Open full card')).toBeNull();
    expect(screen.queryByRole('button', { name: /preview/i })).toBeNull();
    // every tile is a link to the card detail, none is a selection button
    const results = screen.getByRole('list', { name: 'Results' });
    expect(within(results).queryAllByRole('button')).toHaveLength(0);
    expect(within(results).getAllByRole('link')).toHaveLength(cardList.items.length);
    // the filters sidebar and its toggle stay
    expect(screen.getByRole('button', { name: 'Hide filters' })).toBeInTheDocument();
  });

  it('a click on a tile opens the card detail at 1700 px', async () => {
    signedInApi();
    const { where } = await renderApp({ path: '/cards', width: 1700 });
    await userEvent.click(await screen.findByRole('link', { name: /Ayla/ }, LONG));
    expect(await screen.findByRole('dialog', undefined, LONG)).toBeVisible();
    expect(where()).toBe('/cards/OGN/79');
  });

  it('the layout has no third column for a preview', () => {
    const css = readCss(join(SRC_DIR, 'catalog/CatalogPage.module.css'));
    const threeColumns = rules(css).filter((rule) =>
      rule.decls.some(
        (decl) => decl.prop === 'grid-template-columns' && decl.value.split('auto').length > 2,
      ),
    );
    expect(threeColumns).toEqual([]);
  });
});

describe('Cards page views (S5)', () => {
  it('offers Grid and Table only', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const view = screen.getByRole('radiogroup', { name: 'View' });
    expect(
      within(view)
        .getAllByRole('radio')
        .map((radio) => radio.closest('label')?.textContent),
    ).toEqual(['Grid', 'Table']);
  });

  it('a stored list view opens the grid', async () => {
    window.localStorage.setItem('rb_cards_view', 'list');
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    expect(await screen.findByRole('list', { name: 'Results' }, LONG)).toHaveAttribute(
      'data-view',
      'grid',
    );
    expect(screen.getByRole('radio', { name: 'Grid' })).toBeChecked();
  });
});

describe('Battlefields at the bottom of the grid (S3, L2)', () => {
  it('shows the battlefields of the page in their own section after the other cards', async () => {
    signedInApi([battlefield, champion, foilCommon]);
    await renderApp({ path: '/cards', width: 1280 });
    const results = await screen.findByRole('list', { name: 'Results' }, LONG);
    expect(
      within(results)
        .getAllByRole('link')
        .map((link) => link.textContent),
    ).toEqual([expect.stringContaining('Ayla'), expect.stringContaining('Ember Wisp')]);
    const heading = screen.getByRole('heading', { name: 'Battlefields', level: 3 });
    const section = screen.getByRole('region', { name: 'Battlefields' });
    expect(section).toContainElement(heading);
    const altar = within(section).getByRole('link', { name: /Altar of Blood/ });
    expect(altar).toHaveAttribute('href', '/riftbound/app/cards/OGN/300');
    expect(altar.querySelector('[data-shape="landscape"]')).not.toBeNull();
    // the section comes after the other cards
    expect(results.compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
    // the other cards keep the portrait box
    expect(
      within(results).getByRole('link', { name: /Ayla/ }).querySelector('[data-shape]'),
    ).toHaveAttribute('data-shape', 'portrait');
  });

  it('has no Battlefields section when the page has none', async () => {
    signedInApi([champion, foilCommon]);
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.queryByRole('heading', { name: 'Battlefields' })).toBeNull();
  });

  it('a page of battlefields only shows the section alone', async () => {
    signedInApi([battlefield]);
    await renderApp({ path: '/cards', width: 390 });
    expect(await screen.findByRole('heading', { name: 'Battlefields' }, LONG)).toBeVisible();
    expect(screen.queryByRole('list', { name: 'Results' })).toBeNull();
  });

  it('the table keeps one list, in the order of the answer', async () => {
    window.localStorage.setItem('rb_cards_view', 'table');
    signedInApi([battlefield, champion]);
    await renderApp({ path: '/cards', width: 1280 });
    const table = await screen.findByRole('table', {}, LONG);
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows.map((row) => within(row).getAllByRole('link')[0].textContent)).toEqual([
      'Altar of Blood',
      "Ayla, Fury's Champion",
    ]);
    expect(screen.queryByRole('heading', { name: 'Battlefields' })).toBeNull();
  });

  it('is axe clean with the Battlefields section and the per-row control', async () => {
    signedInApi([battlefield, champion]);
    const { container } = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('heading', { name: 'Battlefields' }, LONG);
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe('Hover zoom (S2, S6)', () => {
  it('hovering a grid image shows the card bigger', async () => {
    setHover(true);
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    const tile = await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const image = tile.querySelector('[data-shape]')!;
    fireEvent.mouseEnter(image.parentElement!);
    const zoom = screen.getByTestId('card-zoom');
    expect(zoom.querySelector('img')).toHaveAttribute('src', champion.image_src);
    fireEvent.mouseLeave(image.parentElement!);
    expect(screen.queryByTestId('card-zoom')).toBeNull();
  });

  it('hovering a table image shows the card bigger', async () => {
    setHover(true);
    window.localStorage.setItem('rb_cards_view', 'table');
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    const table = await screen.findByRole('table', {}, LONG);
    const row = within(table).getByRole('link', { name: /Ayla/ }).closest('tr')!;
    const image = row.querySelector('[data-shape]')!;
    fireEvent.mouseEnter(image.parentElement!);
    expect(screen.getByTestId('card-zoom').querySelector('img')).toHaveAttribute(
      'src',
      champion.image_src,
    );
  });

  it('a touch screen gets no zoom', async () => {
    setHover(false);
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    const tile = await screen.findByRole('link', { name: /Ayla/ }, LONG);
    fireEvent.mouseEnter(tile.querySelector('[data-shape]')!.parentElement!);
    expect(screen.queryByTestId('card-zoom')).toBeNull();
  });
});

describe('Cards per row (S7)', () => {
  const columns = (count: number) => `repeat(${count}, minmax(0, 1fr))`;

  it('shows a slider and a number, 1 to 8, 6 by default', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const slider = screen.getByRole('slider', { name: 'Cards per row' });
    const number = screen.getByRole('spinbutton', { name: 'Number of cards per row' });
    for (const input of [slider, number]) {
      expect(input).toHaveAttribute('min', '1');
      expect(input).toHaveAttribute('max', '8');
      expect(input).toHaveValue(input === slider ? '6' : 6);
    }
    expect(screen.getByRole('list', { name: 'Results' }).style.gridTemplateColumns).toBe(
      columns(6),
    );
  });

  it('the slider moves the number and the grid, and the choice is remembered', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    fireEvent.change(screen.getByRole('slider', { name: 'Cards per row' }), {
      target: { value: '3' },
    });
    expect(screen.getByRole('spinbutton', { name: 'Number of cards per row' })).toHaveValue(3);
    expect(screen.getByRole('list', { name: 'Results' }).style.gridTemplateColumns).toBe(
      columns(3),
    );
    expect(window.localStorage.getItem('rb_cards_cols')).toBe('3');
  });

  it('the number moves the slider; a number out of 1-8 is not applied', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    const number = screen.getByRole('spinbutton', { name: 'Number of cards per row' });
    await userEvent.clear(number);
    await userEvent.type(number, '8');
    expect(screen.getByRole('slider', { name: 'Cards per row' })).toHaveValue('8');
    expect(window.localStorage.getItem('rb_cards_cols')).toBe('8');
    await userEvent.clear(number);
    await userEvent.type(number, '9');
    expect(screen.getByRole('slider', { name: 'Cards per row' })).toHaveValue('8');
    expect(screen.getByRole('list', { name: 'Results' }).style.gridTemplateColumns).toBe(
      columns(8),
    );
    await userEvent.tab();
    expect(number).toHaveValue(8);
  });

  it('opens with the stored choice; a bad stored value is 6', async () => {
    window.localStorage.setItem('rb_cards_cols', '4');
    signedInApi();
    const first = await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByRole('slider', { name: 'Cards per row' })).toHaveValue('4');
    first.unmount();
    window.localStorage.setItem('rb_cards_cols', '12');
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    expect(screen.getByRole('slider', { name: 'Cards per row' })).toHaveValue('6');
  });

  it('below 860 px the grid fills the width by itself and the control is hidden', async () => {
    window.localStorage.setItem('rb_cards_cols', '2');
    signedInApi();
    await renderApp({ path: '/cards', width: 390 });
    const results = await screen.findByRole('list', { name: 'Results' }, LONG);
    expect(screen.queryByRole('slider', { name: 'Cards per row' })).toBeNull();
    expect(results.style.gridTemplateColumns).toBe('');
  });

  it('the table has no per-row control', async () => {
    signedInApi();
    await renderApp({ path: '/cards', width: 1280 });
    await screen.findByRole('link', { name: /Ayla/ }, LONG);
    await userEvent.click(screen.getByRole('radio', { name: 'Table' }));
    await screen.findByRole('table', {}, LONG);
    await waitFor(() => expect(screen.queryByRole('slider', { name: 'Cards per row' })).toBeNull());
  });
});
