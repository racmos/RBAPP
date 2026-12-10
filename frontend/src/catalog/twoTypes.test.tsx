// Two-type cards (owner decision 2026-12-02): "Unit Gear" is shown as written, both types.
import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';
import type { CardDetail, CardSummary } from '@/api/types';
import { createI18n } from '@/i18n';
import { cardDetail, cardList, foilCommon } from '@/test/fixtures/cards';
import { API, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';
import { CardDetailView } from './CardDetailView';

const LONG = { timeout: 10000 };

const TWO_TYPES = {
  type: 'Unit',
  supertype: null,
  type_raw: 'Unit Gear',
  types: ['Unit', 'Gear'],
} as const;

const porobot: CardSummary = {
  ...foilCommon,
  set_id: 'VEN',
  card_id: '58',
  key: 'VEN-58',
  name: 'Patched Porobot',
  ...TWO_TYPES,
  types: [...TWO_TYPES.types],
};

async function renderDetail(card: CardDetail) {
  const i18n = await createI18n();
  const { I18nextProvider } = await import('react-i18next');
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={queryClient}>
        <I18nextProvider i18n={i18n}>
          <CardDetailView presentation="page" card={card} />
        </I18nextProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe('two-type cards', () => {
  it('the card detail writes both types in the header and the attributes', async () => {
    await renderDetail({ ...cardDetail, ...TWO_TYPES, types: ['Unit', 'Gear'] });
    expect(screen.getAllByText('Unit Gear')).toHaveLength(2);
  });

  it('the card detail keeps "supertype · type" for a one-type card', async () => {
    await renderDetail(cardDetail);
    expect(screen.getAllByText('Champion · Unit')).toHaveLength(2);
  });

  // The List view is gone (owner feedback 2026-12-10 S5): the table row shows the types.
  it('the cards table writes both types on the row', LONG, async () => {
    window.localStorage.setItem('rb_cards_view', 'table');
    server.use(
      http.get(`${API}/auth/session`, () => signedInSession()),
      http.get(`${API}/cards`, () =>
        HttpResponse.json({
          success: true,
          data: { items: [porobot] },
          meta: { ...cardList.meta, total: 1 },
        }),
      ),
    );
    await renderApp({ path: '/cards', width: 1280 });
    const row = (await screen.findByRole('link', { name: 'Patched Porobot' }, LONG)).closest('tr')!;
    expect(row).toHaveTextContent('Unit Gear');
  });
});
