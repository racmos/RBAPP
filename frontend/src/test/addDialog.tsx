import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { I18nextProvider } from 'react-i18next';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import type { CardSummary, GameMeta } from '@/api/types';
import { AddToCollectionDialog } from '@/collection/AddToCollectionDialog';
import { ToastStack } from '@/components/ui/Toast';
import { createI18n } from '@/i18n';
import { setViewport } from './viewport';

export const ADD_META: Pick<GameMeta, 'conditions' | 'languages' | 'sets'> = {
  conditions: ['MT', 'NM', 'EX', 'GD', 'LP', 'PL', 'PO'],
  languages: ['English', 'French', 'German', 'Spanish', 'Italian'],
  sets: [
    { id: 'OGN', name: 'Origins', released_on: '2024-01-15', card_count: 6 },
    { id: 'OGS', name: 'Proving Grounds', released_on: '2024-03-01', card_count: 24 },
  ],
};

type Options = {
  width?: number;
  offline?: boolean;
  meta?: Pick<GameMeta, 'conditions' | 'languages' | 'sets'>;
  initialCard?: CardSummary | null;
  onClose?: () => void;
  client?: QueryClient;
};

function Where() {
  const location = useLocation();
  return <output data-testid="where">{location.pathname}</output>;
}

/**
 * The add to collection dialog, open, in a router at `/collection` (the Locations link goes to
 * `/locations`), with the toasts. `where()` is the current path.
 */
export async function openAddDialog({
  width = 1280,
  offline = false,
  meta = ADD_META,
  initialCard,
  onClose = () => undefined,
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } }),
}: Options = {}) {
  setViewport(width);
  const i18n = await createI18n();
  const view = render(
    <I18nextProvider i18n={i18n}>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/collection']}>
          <Routes>
            <Route
              path="*"
              element={
                <>
                  <AddToCollectionDialog
                    open
                    onClose={onClose}
                    meta={meta}
                    offline={offline}
                    initialCard={initialCard}
                  />
                  <Where />
                </>
              }
            />
          </Routes>
        </MemoryRouter>
        <ToastStack />
      </QueryClientProvider>
    </I18nextProvider>,
  );
  const where = () => view.getByTestId('where').textContent;
  return { ...view, client, where };
}
