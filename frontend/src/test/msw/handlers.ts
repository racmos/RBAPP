import { HttpResponse, http } from 'msw';
import type { PricePoint } from '@/api/types';
import { cardDetail, cardList } from '@/test/fixtures/cards';
import {
  aylaLines,
  collectionGroups,
  collectionMeta,
  exportCsv,
  importPreview,
  importResult,
  withCard,
} from '@/test/fixtures/collection';
import { aylaLineLocations } from '@/test/fixtures/locations';
import { defaultList } from '@/test/fixtures/wishlists';
import {
  adminProductList,
  boxLine,
  myProducts,
  productDetails,
  productListMeta,
  productPricePoints,
  productSummaries,
} from '@/test/fixtures/products';

/** Base of the API as the SPA sees it (same-origin, behind Nginx). */
export const API = '/riftbound/api/v1';

export const ANON_TOKEN = 'token-anon';
export const USER_TOKEN = 'token-user';

export const USER = {
  id: 7,
  username: 'ada',
  email: 'ada@example.com' as string | null,
  is_admin: false,
  display_name: null as string | null,
  avatar_url: null as string | null,
};
export const NO_PREFS = {
  density: null,
  accent: null,
  bg_intensity: null,
  collection_view: null,
  playset_size: null,
};

/** `GET /me` of `USER` (F9-b S7): no profile yet, a member since March 2026. */
export const ME = {
  user: USER,
  profile: {
    display_name: null as string | null,
    bio: null as string | null,
    country: null as string | null,
    city: null as string | null,
    avatar_url: null as string | null,
    updated_at: null as string | null,
  },
  security: {
    has_password: true,
    password_changed_at: null,
    member_since: '2026-03-05T10:00:00Z',
    mfa: { available: true, enabled: false, pending: false, recovery_codes_left: 0 },
    sessions_active: 1,
    api_key: null,
    connections: [],
    reauth_until: null,
  },
};

export const ok = <T>(data: T, status = 200) =>
  HttpResponse.json({ success: true, data }, { status });

export function failure(
  status: number,
  body: {
    error?: string;
    message?: string;
    code?: string;
    params?: Record<string, unknown>;
    details?: unknown[];
  } = {},
  headers: Record<string, string> = {},
) {
  return HttpResponse.json(
    { success: false, error: 'Error', message: 'Something went wrong', ...body },
    { status, headers },
  );
}

export const anonymousSession = () => ok({ authenticated: false, csrf_token: ANON_TOKEN });

export const signedInSession = (prefs: Record<string, unknown> = NO_PREFS) =>
  ok({ authenticated: true, csrf_token: USER_TOKEN, user: USER, prefs });

export const ADMIN = { ...USER, id: 1, username: 'root', is_admin: true };
export const adminSession = () =>
  ok({ authenticated: true, csrf_token: USER_TOKEN, user: ADMIN, prefs: NO_PREFS });

/**
 * Default handlers: an anonymous visitor on a server without captcha. Tests override what they
 * exercise with `server.use(...)`; any request without a handler fails the test.
 */
export const handlers = [
  http.get(`${API}/auth/session`, () => anonymousSession()),
  http.post(`${API}/auth/login`, () => ok({ user: USER })),
  http.post(`${API}/auth/logout`, () => ok({})),
  http.post(`${API}/auth/register`, () => ok({ user: { id: 8, username: 'new' } }, 201)),
  http.get(`${API}/auth/captcha`, () => ok({ provider: 'none', challenge: null })),
  http.get(`${API}/meta/config`, () =>
    ok({
      env: 'test',
      registration_open: true,
      captcha: { provider: 'none', required_for: [] },
      csrf: { header: 'X-CSRFToken' },
      countries: ['ES', 'FR', 'GB', 'US'],
    }),
  ),
  http.get(`${API}/me`, () => ok(ME)),
  http.get(`${API}/me/sessions`, () => ok({ items: [] })),
  http.get(`${API}/me/api-key`, () => ok({ api_key: null })),
  http.get(`${API}/me/prefs`, () => ok({ prefs: NO_PREFS })),
  http.patch(`${API}/me/prefs`, () => ok({ prefs: NO_PREFS })),
  http.get(`${API}/meta/game`, () =>
    ok({
      modes: ['1v1', '2v2'],
      domains: ['Fury', 'Calm', 'Mind', 'Body', 'Chaos', 'Order', 'Colorless'],
      types: ['Legend', 'Unit', 'Spell', 'Gear', 'Rune', 'Battlefield'],
      supertypes: ['Champion', 'Signature', 'Token', 'Basic'],
      rarities: ['Common', 'Uncommon', 'Rare', 'Epic', 'Showcase'],
      sets: [{ id: 'OGN', name: 'Origins', released_on: '2024-01-15', card_count: 6 }],
      price: { provider: 'cardmarket', currency: 'EUR', updated_on: '2026-10-25T00:00:00Z' },
      rules: {
        deck: {
          main_size: 39,
          total_with_champion: 40,
          runes: 12,
          battlefields: 3,
          sideboard: 10,
          copies_max: 3,
          workbench_max: 100,
        },
      },
      conditions: ['MT', 'NM', 'EX', 'GD', 'LP', 'PL', 'PO'],
      languages: ['English', 'French', 'German', 'Spanish', 'Italian'],
    }),
  ),
  // The real `GET /cards` envelope carries `meta` next to `data` (F2-c contract).
  http.get(`${API}/cards`, ({ request }) => {
    const url = new URL(request.url);
    const perPage = Math.min(Number(url.searchParams.get('per_page')) || 50, 200);
    const page = Math.max(Number(url.searchParams.get('page')) || 1, 1);
    const q = url.searchParams.get('q') ?? '';
    const domains = url.searchParams.getAll('domain');
    let items = cardList.items;
    if (q) {
      const needle = q.toLowerCase();
      items = items.filter((card) => card.name.toLowerCase().includes(needle));
    }
    if (domains.length > 0) {
      items = items.filter((card) => domains.some((domain) => card.domains.includes(domain)));
    }
    const total = items.length;
    const pages = Math.max(1, Math.ceil(total / perPage));
    const safePage = Math.min(page, pages);
    const start = (safePage - 1) * perPage;
    const pageItems = items.slice(start, start + perPage);
    return HttpResponse.json(
      {
        success: true,
        data: { items: pageItems },
        meta: { ...cardList.meta, page, per_page: perPage, total, pages },
      },
      { status: 200 },
    );
  }),
  http.get(`${API}/collection`, ({ request }) => {
    const url = new URL(request.url);
    const q = (url.searchParams.get('q') ?? '').toLowerCase();
    const foil = url.searchParams.get('foil');
    const selling = url.searchParams.get('selling');
    let items = collectionGroups;
    if (q) items = items.filter((group) => group.card.name.toLowerCase().includes(q));
    if (foil === 'foil') items = items.filter((group) => group.foil);
    if (foil === 'nonfoil') items = items.filter((group) => !group.foil);
    if (selling === 'yes') items = items.filter((group) => group.sell_qty > 0);
    return HttpResponse.json(
      {
        success: true,
        data: { items },
        meta: { ...collectionMeta, total_groups: items.length, pages: items.length ? 1 : 0 },
      },
      { status: 200 },
    );
  }),
  http.post(`${API}/collection`, async ({ request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return ok({ line: { ...withCard(aylaLines[0]), ...body, id: 9001 }, merged: false }, 201);
  }),
  http.patch(`${API}/collection/:id`, async ({ params, request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return ok({ ...withCard(aylaLines[0]), ...body, id: Number(params.id) });
  }),
  http.delete(`${API}/collection/:id`, ({ params }) =>
    ok({ deleted: { ...withCard(aylaLines[0]), id: Number(params.id) } }),
  ),
  http.post(`${API}/collection/:id/split`, async ({ params, request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return ok({
      source: { ...withCard(aylaLines[0]), id: Number(params.id), qty: 1 },
      target: { ...withCard(aylaLines[0]), ...body, id: 9002 },
      merged: false,
    });
  }),
  http.post(`${API}/collection/bulk`, async ({ request }) => {
    const body = (await request.json()) as { ids: number[]; delete?: boolean };
    if (body.delete) {
      return ok({ deleted: body.ids.map((id) => ({ ...withCard(aylaLines[0]), id })) });
    }
    return ok({ updated: body.ids.length });
  }),
  http.post(`${API}/collection/keep-playset`, async ({ request }) => {
    const body = (await request.json()) as { keep: boolean };
    return ok({
      name: "Ayla, Fury's Champion",
      keep_playset: body.keep,
      kept: 3,
      playset_size: 3,
      playset_short: false,
    });
  }),
  http.get(`${API}/collection/export`, ({ request }) => {
    const cardmarket = new URL(request.url).searchParams.get('format') === 'cardmarket';
    return new HttpResponse(exportCsv, {
      status: 200,
      headers: {
        'Content-Type': 'text/csv; charset=utf-8',
        'Content-Disposition': `attachment; filename="${
          cardmarket ? '20261028101500_cardmarket.csv' : 'rbapp_collection_20261028101500.csv'
        }"`,
        'X-Rows-Exported': '1',
      },
    });
  }),
  http.post(`${API}/collection/import/preview`, () => ok(importPreview)),
  http.post(`${API}/collection/import/commit`, async ({ request }) => {
    const body = (await request.json()) as { mode: string };
    return ok(body.mode === 'replace' ? { ...importResult, replaced: 2 } : importResult);
  }),
  http.get(`${API}/admin/products`, () => ok(adminProductList)),
  http.patch(`${API}/admin/products/:id`, async ({ params, request }) => {
    const product = adminProductList.items.find((item) => String(item.id) === params.id);
    return product
      ? ok({ ...product, ...((await request.json()) as object) })
      : failure(404, { error: 'Not Found' });
  }),
  http.post(`${API}/admin/products/:id/image`, ({ params }) => {
    const product = adminProductList.items.find((item) => String(item.id) === params.id);
    return product
      ? ok({ ...product, image_src: `/riftbound/media/products/${product.id}.png` })
      : failure(404, { error: 'Not Found' });
  }),
  // The real `GET /products` envelope carries `meta` next to `data` (F14-b).
  http.get(`${API}/products`, ({ request }) => {
    const url = new URL(request.url);
    const q = (url.searchParams.get('q') ?? '').toLowerCase();
    const kinds = url.searchParams.getAll('kind');
    const sets = url.searchParams.getAll('set');
    let items = productSummaries;
    if (q) items = items.filter((product) => product.name.toLowerCase().includes(q));
    if (kinds.length > 0) items = items.filter((product) => kinds.includes(product.kind));
    if (sets.length > 0) items = items.filter((product) => sets.includes(product.set_id ?? ''));
    if (url.searchParams.get('owned') === 'owned') {
      items = items.filter((product) => product.owned_qty > 0);
    }
    return HttpResponse.json({
      success: true,
      data: { items },
      meta: { ...productListMeta, total: items.length, pages: items.length ? 1 : 0 },
    });
  }),
  http.get(`${API}/products/:id`, ({ params }) => {
    const product = productDetails[Number(params.id)];
    return product ? ok(product) : failure(404, { error: 'Not Found' });
  }),
  http.get(`${API}/products/:id/prices`, ({ request }) =>
    ok({
      range: new URL(request.url).searchParams.get('range') ?? '90d',
      points: productPricePoints,
    }),
  ),
  http.get(`${API}/me/products`, () => ok(myProducts)),
  http.post(`${API}/me/products`, async ({ request }) => {
    const body = (await request.json()) as Record<string, unknown>;
    return ok({ line: { ...boxLine, ...body, id: 9101 }, merged: false }, 201);
  }),
  http.patch(`${API}/me/products/:id`, async ({ params, request }) => {
    const line = myProducts.items.find((item) => String(item.id) === params.id);
    return line
      ? ok({ ...line, ...((await request.json()) as object) })
      : failure(404, { error: 'Not Found' });
  }),
  http.delete(`${API}/me/products/:id`, ({ params }) => {
    const line = myProducts.items.find((item) => String(item.id) === params.id);
    return line ? ok({ deleted: line }) : failure(404, { error: 'Not Found' });
  }),
  // Storage locations (F16-b): by default the user has none, so screens that read them stay as
  // they were; the locations tests install their own list.
  http.get(`${API}/locations`, () =>
    HttpResponse.json({ success: true, data: { items: [] }, meta: { unassigned_copies: 0 } }),
  ),
  http.get(`${API}/locations/next-code`, () => ok({ code: 'B001-F001-P0001' })),
  http.post(`${API}/locations`, async ({ request }) => {
    const body = (await request.json()) as { code: string; description?: string | null };
    return ok(
      {
        id: 99,
        code: body.code,
        description: body.description ?? null,
        position: 1,
        locked: false,
        // the user's first location is the default one (2026-12-10)
        is_default: true,
        deck_id: null,
        copies: 0,
        cards: 0,
      },
      201,
    );
  }),
  http.get(`${API}/collection/:id/locations`, () => ok(aylaLineLocations)),
  http.put(`${API}/collection/:id/locations`, () => ok(aylaLineLocations)),
  http.post(`${API}/collection/:id/locations/move`, () => ok(aylaLineLocations)),
  // Decks v2 (F5-d): by default the user has none; the deck tests install their own.
  http.get(`${API}/decks`, () => ok({ items: [] })),
  // Wishlists (F3-f-2): the default list the first GET creates; the wishlist tests install a
  // whole in-memory API (`@/test/wishlists`).
  http.get(`${API}/wishlists`, () => ok({ items: [defaultList] })),
  // Wishlist price alerts (F4-g-2): none, so no unread badge; the alert tests install
  // `installAlerts` (`@/test/wishlists`).
  http.get(`${API}/wishlist-alerts`, () =>
    HttpResponse.json({
      success: true,
      data: { items: [] },
      meta: { page: 1, per_page: 25, total: 0, pages: 0, unread_count: 0 },
    }),
  ),
  http.get(`${API}/cards/:setId/:cardId`, () => ok(cardDetail)),
  http.get(`${API}/cards/:setId/:cardId/prices`, ({ request }) => {
    const url = new URL(request.url);
    const range = (url.searchParams.get('range') as '30d' | '90d' | '1y' | 'all') ?? '90d';
    return priceHistory([], { range, foilable: true, product_id: 123456 });
  }),
];

/** Default price history payload for MSW (F2-g). Tests override points/range as needed. */
export function priceHistory(
  points: PricePoint[] = [],
  overrides: Partial<{ range: string; foilable: boolean; product_id: number | null }> = {},
) {
  return ok({
    range: overrides.range ?? '90d',
    currency: 'EUR',
    foilable: overrides.foilable ?? true,
    product_id: overrides.product_id ?? 123456,
    points,
  });
}
