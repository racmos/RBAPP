import { getSession, request, requestFile, requestWithMeta } from './client';
import type {
  AccountChanges,
  AdminCatalog,
  ApiKeyCreated,
  ApiKeyInfo,
  CaptchaData,
  CardDetail,
  CardListMeta,
  CardPricesData,
  CardSummary,
  CollectionAddBody,
  CollectionBulkSet,
  CollectionGroup,
  CollectionLineWithCard,
  CollectionMeta,
  CollectionPatchBody,
  CollectionSplitBody,
  DeckContentV2,
  DeckCreateBody,
  DeckDetail,
  DeckDiff,
  DeckHead,
  DeckImportBody,
  DeckImportPreview,
  DeckImportWarning,
  DeckListItem,
  DeckPatchBody,
  DeckShare,
  DeckToCollectionBody,
  DeckToCollectionPreview,
  DeckToCollectionResult,
  DeckVersionDetail,
  DeckVersionItem,
  DeckVsCollection,
  DeviceSession,
  GameMeta,
  ImportMode,
  ImportPreview,
  ImportResult,
  KeepPlaysetResult,
  LineLocationMove,
  LineLocations,
  LocationBump,
  LocationCreateBody,
  LocationList,
  LocationPatchBody,
  LoginBody,
  LoginResult,
  MeData,
  MetaConfig,
  MfaSetup,
  MfaSignInBody,
  MfaSignInResult,
  MyProductAddBody,
  MyProductPatchBody,
  MyProducts,
  OwnedProductLine,
  Prefs,
  ProductDetail,
  ProductKind,
  ProductListMeta,
  ProductPricesData,
  ProductSummary,
  ProfilePatch,
  ReauthBody,
  RecoveryCodes,
  RegisterBody,
  Session,
  StorageLocation,
  UserPayload,
  Wishlist,
  WishlistLine,
  WishlistLineCreateBody,
  WishlistLinePatchBody,
  WishlistLines,
  WishlistLinesMeta,
  WishlistMoveBody,
  WishlistAlertList,
  WishlistAlert,
  WishlistAlerts,
  WishlistAlertsMeta,
  WishlistMoveResult,
  WishlistPatchBody,
  MissingToWishlistResult,
} from './types';

/** `GET /auth/session` reduced to what the cache keeps; the CSRF token goes to `csrf.ts`. */
export async function fetchSession(): Promise<Session> {
  const data = await getSession();
  return {
    authenticated: data.authenticated,
    user: data.user ?? null,
    prefs: data.prefs ?? null,
    ...(data.mfa_pending ? { mfa_pending: true as const } : {}),
  };
}

/** `POST /auth/login`: `{user}`, or `{mfa_required, methods}` for a 2FA account (F9-e S2). */
export const login = (body: LoginBody) =>
  request<LoginResult>('/auth/login', { method: 'POST', body });

/** `POST /auth/mfa` (F9-e S4): finish a two-factor sign-in. Its 401 answers (`mfa_invalid`,
    `mfa_expired`) never sign the app out (`AUTH_ANSWER_PATHS` in `client.ts`). */
export const completeMfa = (body: MfaSignInBody) =>
  request<MfaSignInResult>('/auth/mfa', { method: 'POST', body });

export const logout = () => request<Record<string, never>>('/auth/logout', { method: 'POST' });

export const register = (body: RegisterBody) =>
  request<{ user: { id: number; username: string } }>('/auth/register', { method: 'POST', body });

export const getCaptcha = (signal?: AbortSignal) =>
  request<CaptchaData>('/auth/captcha', { signal });

export const getMetaConfig = (signal?: AbortSignal) =>
  request<MetaConfig>('/meta/config', { signal });

/** F13-b admin API (F13-f S1). Every mutation invalidates `['admin']`. */
export type AdminSet = {
  id: string;
  name: string;
  release_date: string | null;
  card_count: number;
  declared_count: number | null;
  window: string;
  next_run_at: string | null;
};

export type AdminCard = {
  set_id: string;
  card_id: string;
  key: string;
  name: string;
  domain: string | null;
  type: string | null;
  tags: string | null;
  energy: number | null;
  power: number | null;
  might: number | null;
  ability: string | null;
  rarity: string | null;
  artist: string | null;
  image: string | null;
  image_url: string | null;
  image_src: string | null;
  /** The image file exists on disk (F13-h S2). */
  has_image: boolean;
};

/** What an image upload adds to the item (F13-h): the new file, the one it replaced (kept for
    the Undo until `finalizeAdminImage`), and the stored size. */
export type AdminImageUpload = {
  image: string;
  previous: string | null;
  width: number;
  height: number;
  bytes: number;
};

export const listAdminSets = (signal?: AbortSignal) =>
  request<AdminSet[]>('/admin/sets', { signal });

export const createAdminSet = (body: {
  id: string;
  name: string;
  release_date: string;
  declared_count?: number | null;
}) => request<AdminSet>('/admin/sets', { method: 'POST', body });

export const patchAdminSet = (
  id: string,
  body: {
    id?: string;
    name?: string;
    release_date?: string | null;
    declared_count?: number | null;
  },
) => request<AdminSet>(`/admin/sets/${id}`, { method: 'PATCH', body });

export const deleteAdminSet = (id: string) =>
  request<{ deleted: string }>(`/admin/sets/${id}`, { method: 'DELETE' });

export type AdminCardList = {
  items: AdminCard[];
  meta: { page: number; per_page: number; total: number; pages: number };
};

export const listAdminCards = (params: Record<string, string | string[]>, signal?: AbortSignal) => {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    for (const one of Array.isArray(value) ? value : [value]) query.append(key, one);
  }
  const suffix = query.toString();
  return request<AdminCardList>(`/admin/cards${suffix ? `?${suffix}` : ''}`, { signal });
};

export const createAdminCard = (body: Record<string, unknown>) =>
  request<AdminCard>('/admin/cards', { method: 'POST', body });

export const patchAdminCard = (setId: string, cardId: string, body: Record<string, unknown>) =>
  request<AdminCard>(`/admin/cards/${setId}/${cardId}`, { method: 'PATCH', body });

export const deleteAdminCard = (setId: string, cardId: string) =>
  request<{ deleted: string }>(`/admin/cards/${setId}/${cardId}`, { method: 'DELETE' });

/** `GET /admin/cards/<set>/<id>/copies` item (F13-i G5): a promo or plated copy of a base card. */
export type AdminCardCopy = {
  set_id: string;
  card_id: string;
  name: string;
  type: string | null;
  domain: string | null;
  tags: string | null;
  energy: number | null;
  power: number | null;
  might: number | null;
  ability: string | null;
  rarity: string | null;
  artist: string | null;
  image_src: string | null;
};

/** One fix of a base card to write onto its copies (F13-i G5); `field` is the admin name. */
export type AdminCardCopyChange = {
  field: string;
  old: string | number | null;
  new: string | number;
};

export type AdminCardCopiesResult = {
  applied: { set_id: string; card_id: string; field: string }[];
  skipped: { set_id: string; card_id: string; field: string; reason: 'changed' }[];
};

export const listAdminCardCopies = (setId: string, cardId: string, signal?: AbortSignal) =>
  request<{ items: AdminCardCopy[] }>(`/admin/cards/${setId}/${cardId}/copies`, { signal });

export const applyAdminCardCopies = (
  setId: string,
  cardId: string,
  body: {
    changes: AdminCardCopyChange[];
    copies: { set_id: string; card_id: string }[];
  },
) =>
  request<AdminCardCopiesResult>(`/admin/cards/${setId}/${cardId}/copies/apply`, {
    method: 'POST',
    body,
  });

export const uploadAdminCardImage = (setId: string, cardId: string, file: File) => {
  const form = new FormData();
  form.append('file', file);
  return request<AdminCard & AdminImageUpload>(`/admin/cards/${setId}/${cardId}/image`, {
    method: 'POST',
    body: form,
  });
};

/** `GET /admin/products` item (F14-d): a `ProductSummary` plus the curation fields. */
export type AdminProduct = ProductSummary & {
  hidden: boolean;
  kind_locked: boolean;
  set_locked: boolean;
  rbpdt_type: string;
  updated_at: string | null;
  /** The stored file name and whether the file exists on disk (F13-h S2). */
  image: string | null;
  has_image: boolean;
};

export type AdminProductList = {
  items: AdminProduct[];
  meta: { page: number; per_page: number; total: number; pages: number };
};

/** `kind: null` unlocks the kind; `set_id: null` locks "no set", `'auto'` unlocks the set. */
export type AdminProductPatch = {
  hidden?: boolean;
  kind?: ProductKind | null;
  set_id?: string | null;
};

export const listAdminProducts = (query: string, signal?: AbortSignal) =>
  request<AdminProductList>(`/admin/products${query ? `?${query}` : ''}`, { signal });

export const patchAdminProduct = (id: number, body: AdminProductPatch) =>
  request<AdminProduct>(`/admin/products/${id}`, { method: 'PATCH', body });

export const uploadAdminProductImage = (id: number, file: File) => {
  const form = new FormData();
  form.append('file', file);
  return request<AdminProduct & AdminImageUpload>(`/admin/products/${id}/image`, {
    method: 'POST',
    body: form,
  });
};

/** `GET /admin/images/summary` (F13-h S1): the counters of the Images screen. */
export type AdminImagesSummary = {
  cards: { missing: number; total: number };
  products: { missing: number; total: number };
};

export const getAdminImagesSummary = (signal?: AbortSignal) =>
  request<AdminImagesSummary>('/admin/images/summary', { signal });

/** `POST /admin/images/finalize` (F13-h S7): delete the previous file once its Undo expired;
    the server keeps it when a row still names it. */
export const finalizeAdminImage = (body: {
  type: 'card' | 'product';
  image: string;
  set_id?: string;
}) => request<{ deleted: boolean }>('/admin/images/finalize', { method: 'POST', body });

/** `POST /admin/images/undo` (F13-h S3): give the item its previous image back. */
export type AdminImageUndo =
  | { type: 'card'; set_id: string; card_id: string; image: string; previous: string | null }
  | { type: 'product'; product_id: number; image: string; previous: string | null };

export const undoAdminImage = (body: AdminImageUndo) =>
  request<AdminCard | AdminProduct>('/admin/images/undo', { method: 'POST', body });

export type AdminJob = {
  id: number;
  kind: string;
  status: string;
  requested_by: string | null;
  requested_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
};

export const listAdminJobs = (
  params: Record<string, string | number> = {},
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries({ limit: 100, ...params })) {
    query.set(key, String(value));
  }
  return request<{ items: AdminJob[] }>(`/admin/jobs?${query.toString()}`, { signal });
};

export const getAdminJob = (id: number, signal?: AbortSignal) =>
  request<AdminJob & { params: Record<string, unknown>; result: unknown }>(`/admin/jobs/${id}`, {
    signal,
  });

/** One card sanity finding of `GET /admin/riot/checks` (F13-i G2); `card` is `SET-ID`. */
export type CardCheckItem = {
  set_id: string;
  card_id: string;
  card: string;
  name: string | null;
  rule: string;
  message: string;
};

export type CardChecksList = {
  items: CardCheckItem[];
  meta: {
    page: number;
    per_page: number;
    total: number;
    pages: number;
    /** Rules that failed to run (logged on the server); 0 normally. */
    errors: number;
    /** Every rule name, in the server's order. */
    rules: string[];
    /** Findings per rule over the whole catalog, whatever the `rule` filter. */
    by_rule: Record<string, number>;
  };
};

/** The sanity findings of the stored catalog, computed on read (F13-i G2). */
export const listCardChecks = (
  params: { rule?: string; page?: number; per_page?: number },
  signal?: AbortSignal,
) => {
  const query = new URLSearchParams();
  if (params.rule) query.set('rule', params.rule);
  query.set('page', String(params.page ?? 1));
  query.set('per_page', String(params.per_page ?? 50));
  return request<CardChecksList>(`/admin/riot/checks?${query.toString()}`, { signal });
};

export const startRiotSync = (sets: string[]) =>
  request<{ job_id: number }>('/admin/riot/sync', {
    method: 'POST',
    body: sets.length > 0 ? { sets } : {},
  });

/** Cardmarket load log (CM-a). Timestamps are naive UTC ISO strings. */
export type CardmarketFile = {
  type: string;
  rows: number | null;
  status: string;
  message: string | null;
  loaded_at: string | null;
};
export type CardmarketNewProduct = {
  id_product: number;
  name: string;
  category: string | null;
  type: string | null;
  low_price: number | null;
};
export type CardmarketJobBrief = {
  id: number;
  status: string;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
};
export type CardmarketLoadDay = {
  date: string;
  files: CardmarketFile[];
  status: string;
  products_total: number;
  new_products: number | null;
  new_products_sample: CardmarketNewProduct[];
  unmatched_singles: number | null;
  duration_seconds: number | null;
  job_id: number | null;
};
export type CardmarketLoadDetail = Omit<CardmarketLoadDay, 'new_products_sample'> & {
  new_products_list: CardmarketNewProduct[];
  truncated: boolean;
  job: (CardmarketJobBrief & { result: unknown }) | null;
};
export type CardmarketStatus = {
  last_load: { date: string; status: string; loaded_at: string | null } | null;
  loaded_today: boolean;
  job: CardmarketJobBrief | null;
  unmatched: number;
  unmapped_expansions: number;
  prices_as_of: string | null;
};

export const listCardmarketLoads = (limit: number, signal?: AbortSignal) =>
  request<{ items: CardmarketLoadDay[] }>(`/admin/cardmarket/loads?limit=${limit}`, { signal });

export const getCardmarketLoad = (date: string, signal?: AbortSignal) =>
  request<CardmarketLoadDetail>(`/admin/cardmarket/loads/${encodeURIComponent(date)}`, {
    signal,
  });

export const getCardmarketStatus = (signal?: AbortSignal) =>
  request<CardmarketStatus>('/admin/cardmarket/status', { signal });

/** Queues the `daily_prices` job; 409 `job_running` while one is queued or running. */
export const startCardmarketLoad = () =>
  request<{ job_id: number; job: CardmarketJobBrief }>('/admin/cardmarket/load', {
    method: 'POST',
  });

/** Cardmarket matching workbench (CM-b). A foil slot is `N`, `S` or `null` (one slot). */
export type CardmarketFoil = 'N' | 'S' | null;
export type CardmarketExpansion = { id: number; name: string; set_id: string | null };
export type CardmarketSuggestion = {
  kind: 'card' | 'product';
  /** `SET-ID` for a card, the product id for a product. */
  id: string | number;
  name: string;
  set: string | null;
  number: string | null;
  score: number;
  free_foils: CardmarketFoil[];
};
export type CardmarketUnmatched = {
  id_product: number;
  name: string;
  type: string;
  category: string | null;
  expansion: CardmarketExpansion | null;
  low_price: number | null;
  first_seen_date: string | null;
  suggestions: CardmarketSuggestion[];
};
export type CardmarketPageMeta = { page: number; per_page: number; total: number; pages: number };
export type CardmarketUnmatchedList = {
  items: CardmarketUnmatched[];
  meta: CardmarketPageMeta & { date: string | null };
};
export type CardmarketCandidateCard = {
  set_id: string;
  card_id: string;
  name: string;
  rarity: string | null;
  type: string | null;
  image_src: string | null;
  links: { id_product: number; foil: CardmarketFoil }[];
};
export type CardmarketCandidates = {
  product: {
    id_product: number;
    name: string;
    type: string;
    category: string | null;
    expansion: CardmarketExpansion | null;
    date: string | null;
    link: {
      set_id: string;
      card_id: string;
      foil: CardmarketFoil;
      match_type: string;
    } | null;
  };
  cards: CardmarketCandidateCard[];
  products: { id: number; name: string; set_id: string | null; kind: string; category: string }[];
};
export type CardmarketLink = {
  id_product: number;
  product_name: string | null;
  product_type: string | null;
  in_latest_load: boolean;
  set_id: string;
  card_id: string;
  card_name: string | null;
  foil: CardmarketFoil;
  match_type: string;
  confidence: number | null;
  low_price: number | null;
  price_date: string | null;
};
export type CardmarketLinkList = {
  items: CardmarketLink[];
  meta: CardmarketPageMeta & { conflict_slots: number };
};
export type CardmarketLinkTarget = {
  card: { set_id: string; card_id: string };
  foil: CardmarketFoil;
};
export type CardmarketIgnored = {
  id_product: number;
  name: string;
  low_price: number | null;
  ignored_at: string | null;
};
export type CardmarketProposed = {
  id_product: number;
  product_name: string;
  low_price: number | null;
  set_id: string;
  card_id: string;
  card_name: string;
  foil: CardmarketFoil;
};
export type CardmarketReviewCard = { set: string; id: string; name: string };
export type CardmarketReviewItem = {
  product_id: number;
  name: string;
  expansion_id: number | null;
  reason: string;
  candidates: CardmarketReviewCard[];
} & (
  | { reason_detail?: undefined; detail?: undefined }
  /**
   * CM-m S1: why an `ambiguous` item is ambiguous, when known: its card group has more
   * products on Cardmarket than cards of its set (`products` counts the linked ones too).
   */
  | {
      reason_detail: 'more_printings_than_cards';
      detail: { products: number; cards: number; set_id: string };
    }
  /**
   * CM-n S1: a `no_candidates` item of an expansion mapped to `set_id`, which has no card of its
   * name; `candidates` are the cards of that name in other sets (never linked automatically).
   */
  | {
      reason_detail: 'other_set_only';
      /**
       * CM-o S4: `suggested_set`, only for a set with companion sets (OGNX): where the card
       * belongs, the companion (OGSX) when every candidate is in its base set (OGS), else `set_id`.
       */
      detail: { set_id: string; suggested_set?: string; candidates: CardmarketReviewCard[] };
    }
);
export type CardmarketPreview = {
  date: string | null;
  proposed: number;
  clear: number;
  doubtful: number;
  links: CardmarketProposed[];
  review: CardmarketReviewItem[];
  review_total: number;
};
export type CardmarketApplied = {
  date: string | null;
  linked: number;
  clear: number;
  remaining_clear: number;
  doubtful: number;
  links: CardmarketProposed[];
};
export type CardmarketReviewList = {
  items: CardmarketReviewItem[];
  meta: CardmarketPageMeta & { date: string | null; reasons: Record<string, number> };
};

const withQuery = (path: string, query: string) => (query ? `${path}?${query}` : path);

export const listCardmarketUnmatched = (query: string, signal?: AbortSignal) =>
  request<CardmarketUnmatchedList>(withQuery('/admin/cardmarket/unmatched', query), { signal });

/** Without `q` the API sends the suggested cards; `q` must have 2-100 characters. */
export const getCardmarketCandidates = (idProduct: number, q: string, signal?: AbortSignal) =>
  request<CardmarketCandidates>(
    withQuery(
      `/admin/cardmarket/unmatched/${idProduct}/candidates`,
      q ? new URLSearchParams({ q }).toString() : '',
    ),
    { signal },
  );

export const listCardmarketLinks = (query: string, signal?: AbortSignal) =>
  request<CardmarketLinkList>(withQuery('/admin/cardmarket/links', query), { signal });

export const createCardmarketLink = (idProduct: number, target: CardmarketLinkTarget) =>
  request<CardmarketLink>('/admin/cardmarket/links', {
    method: 'POST',
    body: { id_product: idProduct, card: target.card, foil: target.foil },
  });

export const relinkCardmarketLink = (idProduct: number, target: CardmarketLinkTarget) =>
  request<{ link: CardmarketLink; previous: CardmarketLink }>(
    `/admin/cardmarket/links/${idProduct}`,
    { method: 'PUT', body: { card: target.card, foil: target.foil } },
  );

export const deleteCardmarketLink = (idProduct: number) =>
  request<{ link: CardmarketLink }>(`/admin/cardmarket/links/${idProduct}`, { method: 'DELETE' });

export const listCardmarketIgnored = (signal?: AbortSignal) =>
  request<{ items: CardmarketIgnored[] }>('/admin/cardmarket/ignored', { signal });

export const ignoreCardmarketProduct = (idProduct: number, name: string) =>
  request<{ item: CardmarketIgnored; created: boolean }>('/admin/cardmarket/ignored', {
    method: 'POST',
    body: { id_product: idProduct, name },
  });

/** Restores one name of the id, or every name when `name` is left out. */
export const unignoreCardmarketProduct = (idProduct: number, name?: string) =>
  request<{ removed: { id_product: number; name: string }[] }>(
    withQuery(
      `/admin/cardmarket/ignored/${idProduct}`,
      name ? new URLSearchParams({ name }).toString() : '',
    ),
    { method: 'DELETE' },
  );

export const previewCardmarketAutoMatch = () =>
  request<CardmarketPreview>('/admin/cardmarket/auto-match/preview', { method: 'POST' });

export const applyCardmarketAutoMatch = () =>
  request<CardmarketApplied>('/admin/cardmarket/auto-match/apply', { method: 'POST', body: {} });

export const listCardmarketReview = (query: string, signal?: AbortSignal) =>
  request<CardmarketReviewList>(withQuery('/admin/cardmarket/review', query), { signal });

/** Cardmarket expansions (CM-d): counts are of the latest load; `null` set = not mapped. */
/** A product of an expansion on the latest load: its dearest singles, then its dearest sealed. */
export type CardmarketExpansionSample = {
  id_product: number;
  name: string;
  type: string;
  low_price: number | null;
};
export type CardmarketExpansionItem = {
  id: number;
  name: string | null;
  products_count: number;
  singles_count: number;
  sealed_count: number;
  mapped_set_id: string | null;
  mapped_set_name: string | null;
  sample_products: CardmarketExpansionSample[];
  /** The low prices of its singles on the latest load. */
  price_range: { min: number; max: number } | null;
  /** `YYYY-MM-DD`: the earliest Cardmarket `dateAdded` of its products. */
  first_seen: string | null;
  /** The set of ours most of its linked products point to. */
  suggested_set_id: string | null;
  suggested_set_name: string | null;
  suggested_confidence: number | null;
  suggested_count: number | null;
  linked_count: number;
};
export type CardmarketExpansionSet = { id: string; name: string; release_date: string | null };
export type CardmarketExpansionList = {
  items: CardmarketExpansionItem[];
  sets: CardmarketExpansionSet[];
  meta: { unmapped: number; total: number; date: string | null };
};
/** The fields of a new set, as `POST /admin/sets` takes them but the id (`set_id`). */
export type CardmarketNewSet = {
  name: string;
  release_date: string;
  declared_count: number | null;
};
export type CardmarketExpansionMapped = {
  expansion: CardmarketExpansionItem;
  previous: string | null;
  created_set: AdminSet | null;
};

export const listCardmarketExpansions = (unmappedOnly: boolean, signal?: AbortSignal) =>
  request<CardmarketExpansionList>(
    withQuery('/admin/cardmarket/expansions', unmappedOnly ? 'unmapped=true' : ''),
    { signal },
  );

/** Map (or re-map) to `setId`; with `createSet` the set is created first, in one transaction. */
export const mapCardmarketExpansion = (id: number, setId: string, createSet?: CardmarketNewSet) =>
  request<CardmarketExpansionMapped>(`/admin/cardmarket/expansions/${id}`, {
    method: 'PUT',
    body: createSet ? { set_id: setId, create_set: createSet } : { set_id: setId },
  });

export const unmapCardmarketExpansion = (id: number) =>
  request<{ expansion: CardmarketExpansionItem; previous: string }>(
    `/admin/cardmarket/expansions/${id}/mapping`,
    { method: 'DELETE' },
  );

/**
 * The kind of a product of an expansion (CM-g): `card` for a single, `unused` for a Cardmarket
 * category we do not use (Sets, Sealed Products: never in the catalog), else a product kind.
 */
export type ExpansionProductKind = 'card' | ProductKind | 'unused';

/**
 * A product of an expansion on the latest load (CM-f). `price` is what it is worth that day: a
 * single its low price, a sealed product the first of avg7, trend, low that is not 0; `prices`
 * is null when it has no price row that day. `kind` (CM-g): `card` for a single, else its
 * catalog kind, else the kind of its Cardmarket category.
 */
export type CardmarketExpansionProduct = {
  id_product: number;
  name: string;
  type: 'single' | 'sealed';
  kind: ExpansionProductKind;
  category: string | null;
  category_id: number | null;
  /** `YYYY-MM-DD`: the day Cardmarket added it. */
  date_added: string | null;
  price: number | null;
  price_source: 'low' | 'avg7' | 'trend' | null;
  prices: {
    low: number | null;
    trend: number | null;
    avg7: number | null;
    avg30: number | null;
    avg: number | null;
    low_foil: number | null;
    trend_foil: number | null;
  } | null;
  /** The card of ours it is linked to. */
  linked: { set_id: string; card_id: string; foil: CardmarketFoil } | null;
  /** Its row in our product catalog. */
  catalog: { kind: ProductKind | null; set_id: string | null } | null;
};
export type CardmarketExpansionProducts = {
  expansion: {
    id: number;
    name: string | null;
    mapped_set_id: string | null;
    mapped_set_name: string | null;
  };
  items: CardmarketExpansionProduct[];
  /**
   * `singles` to `first_seen` are of the whole expansion, whatever the filters; `kinds` counts
   * each kind present (card first, then the product kinds; zero kinds left out).
   */
  meta: {
    page: number;
    per_page: number;
    total: number;
    pages: number;
    singles: number;
    sealed: number;
    kinds: { kind: ExpansionProductKind; count: number }[];
    price_range: { min: number; max: number } | null;
    first_seen: string | null;
    date: string | null;
  };
};

/**
 * `query`: `q`, `type` (single, sealed), `kind` (`card` or a product kind), `sort` (name, added)
 * and `page`; the defaults left out.
 */
export const listCardmarketExpansionProducts = (id: number, query: string, signal?: AbortSignal) =>
  request<CardmarketExpansionProducts>(
    withQuery(`/admin/cardmarket/expansions/${id}/products`, query),
    { signal },
  );

/**
 * Missing promo cards (CM-h). A promo set has the id of its base set followed by `X` and its
 * cards the ids of their base cards (OGN-035 -> OGNX-035). PLAT (CM-k), the plated cards, has
 * no base set (`base` null): each card copies a card of its name in another set, its origin
 * (SFD-189 -> PLAT-sfd189); each printing of a legend in that set gets its own (CM-k2).
 */
/**
 * CM-o: a companion promo set whose products are in this set's expansion (OGSX in the Origins
 * Promos expansion of OGNX); the plan proposes its cards too, as copies of cards of `base`.
 */
export type CardmarketPromoCompanion = {
  id: string;
  name: string;
  base: string;
  base_name: string;
};
export type CardmarketPromoSet = {
  id: string;
  name: string;
  base: string | null;
  base_name: string | null;
  expansions: number[];
  /** CM-o: only on a set with companion sets. */
  companions?: CardmarketPromoCompanion[];
  /** Products whose promo card is not in the catalog yet. */
  products_missing: number;
  cards_to_create: number;
};
export type CardmarketPromoSets = { date: string | null; sets: CardmarketPromoSet[] };
/** `create`: the card is to create; `exists`: it is in the catalog; `manual`: link by hand. */
export type CardmarketPromoStatus = 'create' | 'exists' | 'manual';
/**
 * `ambiguous_base`: several origin cards of the name (PLAT) or base cards of the name in the base
 * sets of a promo set and of its companions (CM-o: OGN and OGS), in `candidates`.
 */
export type CardmarketPromoReason =
  | 'clone'
  | 'in_catalog'
  | 'no_base_card'
  | 'no_slot'
  | 'no_metacard'
  | 'invalid_base'
  | 'ambiguous_base';
/** A card of the catalog in a promo plan: the base (or origin) card, or a candidate. */
export type CardmarketPromoCard = {
  set_id: string;
  card_id: string;
  name: string;
  rarity: string | null;
  type: string | null;
};
/**
 * One promo card (with every product it absorbs: a common's normal and foil products) or one
 * product left to link by hand; `product_id`, `product_name` and `price` are of the cheapest.
 */
export type CardmarketPromoItem = {
  product_id: number;
  product_ids: number[];
  product_name: string;
  price: number | null;
  expansion_id: number | null;
  products: { id: number; name: string; price: number | null; foil: CardmarketFoil }[];
  /** The base card (the origin card for PLAT) the card copies. */
  base: CardmarketPromoCard | null;
  /**
   * PLAT items (else empty) and the `ambiguous_base` items of a promo set (CM-o): the origin or
   * base cards of the name.
   */
  candidates?: CardmarketPromoCard[];
  /**
   * PLAT items only (CM-k2): the ids of the PLAT cards of this name with the old id format
   * (`189` instead of `sfd189`); they settle nothing and the admin deletes them (else empty).
   */
  stray_cards?: string[];
  proposed: { set_id: string; card_id: string } | null;
  status: CardmarketPromoStatus;
  reason: CardmarketPromoReason;
};
export type CardmarketPromoPlan = {
  set: {
    id: string;
    name: string;
    base: string | null;
    base_name: string | null;
    expansions: number[];
    /** CM-o: only on a set with companion sets; items may propose cards in them. */
    companions?: CardmarketPromoCompanion[];
  };
  date: string | null;
  items: CardmarketPromoItem[];
  summary: {
    cards_to_create: number;
    products_to_create: number;
    exists: number;
    manual: number;
    products: number;
  };
};
export type CardmarketPromoCreated = {
  created: {
    set_id: string;
    card_id: string;
    name: string;
    base: { set_id: string; card_id: string };
    product_ids: number[];
  }[];
  skipped: { set_id: string; card_id: string; reason: string; product_ids: number[] }[];
};

export const listCardmarketPromoSets = (signal?: AbortSignal) =>
  request<CardmarketPromoSets>('/admin/cardmarket/promo-cards', { signal });

export const getCardmarketPromoPlan = (setId: string, signal?: AbortSignal) =>
  request<CardmarketPromoPlan>(
    withQuery('/admin/cardmarket/promo-cards', new URLSearchParams({ set: setId }).toString()),
    { signal },
  );

/** Create the promo cards of the items holding `productIds`, in one transaction. */
export const createCardmarketPromoCards = (setId: string, productIds: number[]) =>
  request<CardmarketPromoCreated>('/admin/cardmarket/promo-cards', {
    method: 'POST',
    body: { set_id: setId, product_ids: productIds },
  });

/**
 * Missing printings (CM-m): card groups with more Cardmarket products than catalog cards of
 * their set. The extra printing is the signed card (owner answer 2026-11-24): a copy of the
 * highest-rank printing (`base`) with the id `<id>s` and the rarity Showcase.
 */
export type CardmarketPrintingStatus = 'create' | 'exists' | 'manual';
export type CardmarketPrintingReason =
  | 'clone'
  | 'in_catalog'
  | 'no_plain_printing'
  | 'foil_pair'
  | 'letter_variant'
  | 'several_extra_products'
  | 'id_taken'
  | 'invalid_base';
export type CardmarketPrintingCard = {
  set_id: string;
  card_id: string;
  name: string;
  rarity: string | null;
};
export type CardmarketPrintingGroup = {
  metacard: number;
  name: string;
  /** By price, the unpriced ones last; `linked` = the card a product is linked to. */
  products: {
    id: number;
    name: string;
    price: number | null;
    linked: { set_id: string; card_id: string; foil: CardmarketFoil } | null;
  }[];
  /** The cards of the set with that name, by rank. */
  cards: CardmarketPrintingCard[];
  /** The printing the new card copies (the highest-rank plain one), or null. */
  base: CardmarketPrintingCard | null;
  proposed: { set_id: string; card_id: string; rarity: string | null } | null;
  status: CardmarketPrintingStatus;
  reason: CardmarketPrintingReason;
};
export type CardmarketMissingPrintings = {
  date: string | null;
  sets: { set_id: string; set_name: string; groups: CardmarketPrintingGroup[] }[];
  summary: { groups: number; cards_to_create: number; exists: number; manual: number };
};
export type CardmarketPrintingsCreated = {
  created: {
    set_id: string;
    card_id: string;
    name: string;
    rarity: string | null;
    copy_of: { set_id: string; card_id: string };
    product_ids: number[];
  }[];
  skipped: { set_id: string; card_id: string; reason: string }[];
};

export const listCardmarketMissingPrintings = (signal?: AbortSignal) =>
  request<CardmarketMissingPrintings>('/admin/cardmarket/missing-printings', { signal });

/** Create the proposed cards `items` in one transaction; Auto-match links them later. */
export const createCardmarketMissingPrintings = (items: { set_id: string; card_id: string }[]) =>
  request<CardmarketPrintingsCreated>('/admin/cardmarket/missing-printings', {
    method: 'POST',
    body: { items },
  });

/** `GET /admin/overview` (F13-a, extended in F13-e with the `riot` block). */
export type AdminRiotActive = {
  id: string;
  name: string;
  window: string;
  next_run_at: string | null;
};
export type AdminRiot = {
  pending_changes: number;
  active_sets: AdminRiotActive[];
  last_sync: {
    job_id: number;
    status: string;
    finished_at: string | null;
    trigger: string;
  } | null;
  placeholder_sets: string[];
};

/** The Cardmarket health of the overview (CM-e): the same values as `/admin/cardmarket/status`. */
export type AdminCardmarketHealth = {
  last_load: { date: string; status: string } | null;
  loaded_today: boolean;
  job_status: string | null;
  unmatched: number;
  unmapped_expansions: number;
};

/** The card sanity findings of the overview (F13-i G2): total and per rule. */
export type AdminCardChecks = { total: number; by_rule: Record<string, number> };

// `cardmarket` and `card_checks` are optional: an older API does not send them (additive keys).
export const getAdminOverview = (signal?: AbortSignal) =>
  request<{
    catalog: AdminCatalog;
    riot: AdminRiot;
    cardmarket?: AdminCardmarketHealth;
    card_checks?: AdminCardChecks;
  }>('/admin/overview', { signal });

/** One `rbadminaudit` row (CM-e); `actor` null is the system (a job or the CLI). */
export type AdminAuditItem = {
  id: number;
  created_at: string;
  actor: { id: number | null; username: string } | null;
  action: string;
  target_type: string;
  target_id: string | null;
  detail: unknown;
};

export type AdminAuditList = {
  items: AdminAuditItem[];
  meta: { page: number; per_page: number; total: number; pages: number };
};

export type AdminAuditFacets = {
  actions: { action: string; count: number }[];
  target_types: { target_type: string; count: number }[];
};

/** `GET /admin/audit`; the caller builds the query (`admin/audit/format.ts::auditApiQuery`). */
export const listAdminAudit = (query: string, signal?: AbortSignal) =>
  request<AdminAuditList>(query ? `/admin/audit?${query}` : '/admin/audit', { signal });

export const getAdminAuditFacets = (signal?: AbortSignal) =>
  request<AdminAuditFacets>('/admin/audit/facets', { signal });

/** `PATCH /me/prefs`: absent fields stay, `null` resets to Auto (PREF-4). Returns the full prefs. */
export const patchPrefs = async (changes: Partial<Prefs>): Promise<Prefs> =>
  (await request<{ prefs: Prefs }>('/me/prefs', { method: 'PATCH', body: changes })).prefs;

/** `PATCH /me/account`: only the fields sent change; a new password needs the current one. */
export const patchAccount = async (changes: AccountChanges): Promise<UserPayload> =>
  (await request<{ user: UserPayload }>('/me/account', { method: 'PATCH', body: changes })).user;

/** `GET /me` (F9-b S7): the user, the private profile and the security summary. */
export const getMe = (signal?: AbortSignal) => request<MeData>('/me', { signal });

/** `PATCH /me` (F9-b S8): absent = unchanged, `null` or blank = cleared. Returns `GET /me`. */
export const patchMe = (changes: ProfilePatch) =>
  request<MeData>('/me', { method: 'PATCH', body: changes });

/** `POST /me/avatar` (F9-c S3): multipart field `file`; returns the new versioned URL. */
export const uploadAvatar = (file: File) => {
  const form = new FormData();
  form.append('file', file);
  return request<{ avatar_url: string }>('/me/avatar', { method: 'POST', body: form });
};

/** `DELETE /me/avatar` (F9-c S4): removes the photo (idempotent). */
export const deleteAvatar = () => request<{ avatar_url: null }>('/me/avatar', { method: 'DELETE' });

/** `POST /me/reauth` (F9-b S11): re-authenticate the current session for 10 minutes. */
export const reauth = (body: ReauthBody) =>
  request<{ reauth_until: string }>('/me/reauth', { method: 'POST', body });

/** `POST /me/2fa/setup` (F9-d S7, re-auth): a new pending secret, its URI and QR code. */
export const setupMfa = () => request<MfaSetup>('/me/2fa/setup', { method: 'POST' });

/** `POST /me/2fa/enable` (F9-d S8, re-auth): confirm the setup with a code; returns the
    recovery codes. A wrong code is a 400 `mfa_invalid`. */
export const enableMfa = (code: string) =>
  request<RecoveryCodes>('/me/2fa/enable', { method: 'POST', body: { code } });

/** `POST /me/2fa/disable` (F9-d S9, re-auth): turn 2FA off with a TOTP or a recovery code. */
export const disableMfa = (code: string) =>
  request<{ revoked_sessions: number }>('/me/2fa/disable', { method: 'POST', body: { code } });

/** `POST /me/2fa/recovery-codes` (F9-d S10, re-auth): ten new codes replace the old ones. */
export const regenerateRecoveryCodes = () =>
  request<RecoveryCodes>('/me/2fa/recovery-codes', { method: 'POST' });

/** `GET /me/sessions` (F9-a S10): the active sessions, the current one first. */
export const listSessions = async (signal?: AbortSignal): Promise<DeviceSession[]> =>
  (await request<{ items: DeviceSession[] }>('/me/sessions', { signal })).items;

/** `DELETE /me/sessions/<id>` (F9-a S11): end one session; a 404 when it is already gone. */
export const revokeSession = (id: number) =>
  request<{ revoked: number; current: boolean }>(`/me/sessions/${id}`, { method: 'DELETE' });

/** `DELETE /me/sessions` (F9-a S12): end every other session; returns how many ended. */
export const revokeOtherSessions = async (): Promise<number> =>
  (await request<{ revoked: number }>('/me/sessions', { method: 'DELETE' })).revoked;

/** `GET /me/api-key` (F9-h S3): the personal API key's info, `null` without one. */
export const getApiKey = async (signal?: AbortSignal): Promise<ApiKeyInfo | null> =>
  (await request<{ api_key: ApiKeyInfo | null }>('/me/api-key', { signal })).api_key;

/** `POST /me/api-key` (F9-h S4, re-auth): a new key that replaces the old one at once. The key
    is in this answer only. */
export const createApiKey = () => request<ApiKeyCreated>('/me/api-key', { method: 'POST' });

/** `DELETE /me/api-key` (F9-h S5): revoke the key; idempotent. */
export const deleteApiKey = async (): Promise<null> =>
  (await request<{ api_key: null }>('/me/api-key', { method: 'DELETE' })).api_key;

/** `GET /meta/game` (F2-h S2). */
export const getGameMeta = (signal?: AbortSignal) => request<GameMeta>('/meta/game', { signal });

/** `GET /cards` (F2-h S2). The caller serialises the params with `serializeCatalogParams`.
    `meta` travels at the envelope level (F2-c contract), so this keeps it via `requestWithMeta`. */
export const listCards = (query: string, signal?: AbortSignal) =>
  requestWithMeta<{ items: CardSummary[] }, CardListMeta>(`/cards${query ? `?${query}` : ''}`, {
    signal,
  });

/** `GET /cards/:set/:id` (F2-d). */
export const getCard = (setId: string, cardId: string, signal?: AbortSignal) =>
  request<CardDetail>(`/cards/${encodeURIComponent(setId)}/${encodeURIComponent(cardId)}`, {
    signal,
  });

export type PriceRange = '30d' | '90d' | '1y' | 'all';

/** `GET /cards/:set/:id/prices` (F2-d / F2-g). */
export const getCardPrices = (
  setId: string,
  cardId: string,
  range: PriceRange,
  signal?: AbortSignal,
) =>
  request<CardPricesData>(
    `/cards/${encodeURIComponent(setId)}/${encodeURIComponent(cardId)}/prices?range=${range}`,
    { signal },
  );

// --- Collection (F3-b, F3-c) ---

/** `GET /collection`; the caller serialises the params with `serializeCollectionParams`. */
export const listCollection = (query: string, signal?: AbortSignal) =>
  requestWithMeta<{ items: CollectionGroup[] }, CollectionMeta>(
    `/collection${query ? `?${query}` : ''}`,
    { signal },
  );

export const addCollectionLine = (body: CollectionAddBody) =>
  request<{ line: CollectionLineWithCard; merged: boolean }>('/collection', {
    method: 'POST',
    body,
  });

export const patchCollectionLine = (id: number, body: CollectionPatchBody) =>
  request<CollectionLineWithCard>(`/collection/${id}`, { method: 'PATCH', body });

export const deleteCollectionLine = (id: number) =>
  request<{ deleted: CollectionLineWithCard }>(`/collection/${id}`, { method: 'DELETE' });

export const splitCollectionLine = (id: number, body: CollectionSplitBody) =>
  request<{ source: CollectionLineWithCard; target: CollectionLineWithCard; merged: boolean }>(
    `/collection/${id}/split`,
    { method: 'POST', body },
  );

export const keepPlayset = (body: { set_id: string; card_id: string; keep: boolean }) =>
  request<KeepPlaysetResult>('/collection/keep-playset', { method: 'POST', body });

export const bulkSetCollection = (ids: number[], set: CollectionBulkSet) =>
  request<{ updated: number }>('/collection/bulk', { method: 'POST', body: { ids, set } });

export const bulkDeleteCollection = (ids: number[]) =>
  request<{ deleted: CollectionLineWithCard[] }>('/collection/bulk', {
    method: 'POST',
    body: { ids, delete: true },
  });

// --- Collection export and import (F3-d, F3-e) ---

/** `GET /collection/export`; the caller builds the query (filters, `format`, `only_selling`). */
export const exportCollection = (query: string, signal?: AbortSignal) =>
  requestFile(`/collection/export${query ? `?${query}` : ''}`, { signal });

export const previewCollectionImport = (text: string) =>
  request<ImportPreview>('/collection/import/preview', { method: 'POST', body: { text } });

export const commitCollectionImport = (previewId: string, mode: ImportMode) =>
  request<ImportResult>('/collection/import/commit', {
    method: 'POST',
    body: { preview_id: previewId, mode },
  });

// --- Products (F14-b) and owned products (F14-c) ---

/** `GET /products`; the caller serialises the params with `serializeProductParams`. */
export const listProducts = (query: string, signal?: AbortSignal) =>
  requestWithMeta<{ items: ProductSummary[] }, ProductListMeta>(
    `/products${query ? `?${query}` : ''}`,
    { signal },
  );

export const getProduct = (id: number, signal?: AbortSignal) =>
  request<ProductDetail>(`/products/${id}`, { signal });

export const getProductPrices = (id: number, range: PriceRange, signal?: AbortSignal) =>
  request<ProductPricesData>(`/products/${id}/prices?range=${range}`, { signal });

export const listMyProducts = (signal?: AbortSignal) =>
  request<MyProducts>('/me/products', { signal });

export const addMyProduct = (body: MyProductAddBody) =>
  request<{ line: OwnedProductLine; merged: boolean }>('/me/products', { method: 'POST', body });

export const patchMyProduct = (id: number, body: MyProductPatchBody) =>
  request<OwnedProductLine>(`/me/products/${id}`, { method: 'PATCH', body });

export const deleteMyProduct = (id: number) =>
  request<{ deleted: OwnedProductLine }>(`/me/products/${id}`, { method: 'DELETE' });

// --- Storage locations (F16-b) ---

/** `GET /locations`: the user's locations in their order and the unassigned copies. */
export const listLocations = async (signal?: AbortSignal): Promise<LocationList> => {
  const { data, meta } = await requestWithMeta<
    { items: StorageLocation[] },
    { unassigned_copies: number }
  >('/locations', { signal });
  return { items: data.items, unassigned: meta?.unassigned_copies ?? 0 };
};

export const createLocation = (body: LocationCreateBody) =>
  request<StorageLocation>('/locations', { method: 'POST', body });

/** `GET /locations/next-code`: `code` is null when `after` has no `B001-F001-P0001` pattern. */
export const suggestLocationCode = (bump: LocationBump, after?: string, signal?: AbortSignal) => {
  const query = new URLSearchParams({ bump });
  if (after) query.set('after', after);
  return request<{ code: string | null }>(`/locations/next-code?${query.toString()}`, { signal });
};

export const patchLocation = (id: number, body: LocationPatchBody) =>
  request<StorageLocation>(`/locations/${id}`, { method: 'PATCH', body });

export const deleteLocation = (id: number) =>
  request<{ deleted: StorageLocation }>(`/locations/${id}`, { method: 'DELETE' });

/** `PUT /locations/order`: every id of the user, once, in the new order. */
export const reorderLocations = (ids: number[]) =>
  request<{ items: StorageLocation[] }>('/locations/order', { method: 'PUT', body: { ids } });

export const getLineLocations = (lineId: number, signal?: AbortSignal) =>
  request<LineLocations>(`/collection/${lineId}/locations`, { signal });

/** Replaces the line's assignment; a locked location must keep its quantity. */
export const putLineLocations = (
  lineId: number,
  assignments: { location_id: number; qty: number }[],
) =>
  request<LineLocations>(`/collection/${lineId}/locations`, {
    method: 'PUT',
    body: { assignments },
  });

export const moveLineLocations = (lineId: number, body: LineLocationMove) =>
  request<LineLocations>(`/collection/${lineId}/locations/move`, { method: 'POST', body });

// --- Decks v2 (F5-d, F5-e, F5-g) ---

export const listDecks = (signal?: AbortSignal) =>
  request<{ items: DeckListItem[] }>('/decks', { signal });

export const getDeck = (id: number, signal?: AbortSignal) =>
  request<DeckDetail>(`/decks/${id}`, { signal });

export const createDeck = (body: DeckCreateBody) =>
  request<DeckDetail>('/decks', { method: 'POST', body });

export const patchDeck = (id: number, body: DeckPatchBody) =>
  request<DeckDetail>(`/decks/${id}`, { method: 'PATCH', body });

export const deleteDeck = (id: number) =>
  request<{ deleted: DeckHead }>(`/decks/${id}`, { method: 'DELETE' });

/** Autosave of the current version; a hard limit answers 400 `deck_limit_exceeded`. */
export const putDeckContent = (id: number, content: DeckContentV2) =>
  request<DeckDetail>(`/decks/${id}/content`, { method: 'PUT', body: { content } });

export const listDeckVersions = (id: number, signal?: AbortSignal) =>
  request<{ items: DeckVersionItem[] }>(`/decks/${id}/versions`, { signal });

export const getDeckVersion = (id: number, seq: number, signal?: AbortSignal) =>
  request<DeckVersionDetail>(`/decks/${id}/versions/${seq}`, { signal });

/** Snapshot of the current content as a new version (`{}` without a note). */
export const createDeckVersion = (id: number, note?: string) =>
  request<DeckVersionDetail>(`/decks/${id}/versions`, {
    method: 'POST',
    body: note ? { note } : {},
  });

/** Version `seq` copied into a new current version (note `Restored from version <seq>.`). */
export const restoreDeckVersion = (id: number, seq: number) =>
  request<DeckVersionDetail>(`/decks/${id}/versions/${seq}/restore`, { method: 'POST' });

/** What changed from version `a` to version `b`, per zone and printing. */
export const diffDeckVersions = (id: number, a: number, b: number, signal?: AbortSignal) =>
  request<DeckDiff>(`/decks/${id}/diff?a=${a}&b=${b}`, { signal });

export const previewDeckImport = (text: string) =>
  request<DeckImportPreview>('/decks/import/preview', { method: 'POST', body: { text } });

export const importDeck = (body: DeckImportBody) =>
  request<DeckDetail & { warnings: DeckImportWarning[] }>('/decks/import', {
    method: 'POST',
    body,
  });

/** The text export read as text (the app copies it, never downloads it). */
export const exportDeckText = async (id: number, signal?: AbortSignal) =>
  (await requestFile(`/decks/${id}/export?format=text`, { signal })).blob.text();

/** A new private deck with the current content; `name` defaults to `<name> (copy)` (#107). */
export const duplicateDeck = (id: number, name?: string) =>
  request<DeckDetail>(`/decks/${id}/duplicate`, {
    method: 'POST',
    body: name ? { name } : {},
  });

export const shareDeck = (id: number) =>
  request<DeckShare>(`/decks/${id}/share`, { method: 'POST' });

export const unshareDeck = (id: number) =>
  request<{ share: null }>(`/decks/${id}/share`, { method: 'DELETE' });

/** The current version against the caller's collection (F5-f). */
export const getDeckVsCollection = (id: number, signal?: AbortSignal) =>
  request<DeckVsCollection>(`/decks/${id}/vs-collection`, { signal });

/** The missing copies of a deck into a wishlist (the default list without `wishlistId`). */
export const missingToWishlist = (id: number, wishlistId?: number) =>
  request<MissingToWishlistResult>(`/decks/${id}/missing-to-wishlist`, {
    method: 'POST',
    body: wishlistId ? { wishlist_id: wishlistId } : {},
  });

/** "Add deck to collection": the deck's zones with the printings of every card name. */
export const getDeckToCollection = (id: number, signal?: AbortSignal) =>
  request<DeckToCollectionPreview>(`/decks/${id}/to-collection`, { signal });

/** Add the chosen copies of a deck to the collection, in one location (all or nothing). */
export const addDeckToCollection = (id: number, body: DeckToCollectionBody) =>
  request<DeckToCollectionResult>(`/decks/${id}/to-collection`, { method: 'POST', body });

// --- Wishlists (F3-f-2) ---

/** `GET /wishlists`: the user's lists in order; the first call creates the default list. */
export const listWishlists = (signal?: AbortSignal) =>
  request<{ items: Wishlist[] }>('/wishlists', { signal });

export const createWishlist = (name: string) =>
  request<Wishlist>('/wishlists', { method: 'POST', body: { name } });

/** Rename and/or star (`is_default: true` unstars the previous default). */
export const patchWishlist = (id: number, body: WishlistPatchBody) =>
  request<Wishlist>(`/wishlists/${id}`, { method: 'PATCH', body });

/** Deletes a list that is not the default; the answer can rebuild it (Undo). */
export const deleteWishlist = (id: number) =>
  request<{ deleted: Wishlist; lines: WishlistLine[] }>(`/wishlists/${id}`, { method: 'DELETE' });

/** `PUT /wishlists/order`: every id of the user, once, in the new order. */
export const reorderWishlists = (ids: number[]) =>
  request<{ items: Wishlist[] }>('/wishlists/order', { method: 'PUT', body: { ids } });

/** `GET /wishlists/:id/lines[?q=]`: every line (at most 100) with its indicators. */
export const listWishlistLines = async (
  id: number,
  q: string,
  signal?: AbortSignal,
): Promise<WishlistLines> => {
  const query = q ? `?${new URLSearchParams({ q }).toString()}` : '';
  const { data, meta } = await requestWithMeta<{ items: WishlistLine[] }, WishlistLinesMeta>(
    `/wishlists/${id}/lines${query}`,
    { signal },
  );
  return {
    items: data.items,
    meta: meta ?? {
      total: data.items.length,
      line_count: data.items.length,
      max_lines: 100,
      market_total: 0,
      unpriced: 0,
    },
  };
};

/** 201 for a new line, 200 with `merged: true` when it summed into the same target. */
export const addWishlistLine = (id: number, body: WishlistLineCreateBody) =>
  request<{ line: WishlistLine; merged: boolean }>(`/wishlists/${id}/lines`, {
    method: 'POST',
    body,
  });

export const patchWishlistLine = (id: number, lineId: number, body: WishlistLinePatchBody) =>
  request<WishlistLine>(`/wishlists/${id}/lines/${lineId}`, { method: 'PATCH', body });

/** The answer can be posted back to restore the line (Undo). */
export const deleteWishlistLine = (id: number, lineId: number) =>
  request<{ deleted: WishlistLine }>(`/wishlists/${id}/lines/${lineId}`, { method: 'DELETE' });

/** Moves or copies lines to another list, all or nothing. */
export const moveWishlistLines = (id: number, body: WishlistMoveBody) =>
  request<WishlistMoveResult>(`/wishlists/${id}/lines/move`, { method: 'POST', body });

// --- Wishlist price alerts (F4-g-2) ---

export type WishlistAlertsQuery = { unread?: boolean; page?: number; perPage?: 25 | 50 | 100 };

/** `GET /wishlist-alerts`: newest first; `meta.unread_count` counts every unread alert. */
export const listWishlistAlerts = async (
  { unread = false, page = 1, perPage = 25 }: WishlistAlertsQuery = {},
  signal?: AbortSignal,
): Promise<WishlistAlerts> => {
  const params = new URLSearchParams({ page: String(page), per_page: String(perPage) });
  if (unread) params.set('unread', 'true');
  const { data, meta } = await requestWithMeta<{ items: WishlistAlert[] }, WishlistAlertsMeta>(
    `/wishlist-alerts?${params.toString()}`,
    { signal },
  );
  return {
    items: data.items,
    meta: meta ?? {
      page,
      per_page: perPage,
      total: data.items.length,
      pages: data.items.length ? 1 : 0,
      unread_count: data.items.filter((item) => item.read_at === null).length,
    },
  };
};

/** `GET /wishlist-alerts/:id/lists`: the user's lists that hold the alert's card now. */
export const listWishlistAlertLists = (id: number, signal?: AbortSignal) =>
  request<{ items: WishlistAlertList[] }>(`/wishlist-alerts/${id}/lists`, { signal });

/** `POST /wishlist-alerts/read`: the alerts `ids`, or every unread one when `ids` is absent. */
export const readWishlistAlerts = (ids?: number[]) =>
  request<{ marked: number }>('/wishlist-alerts/read', {
    method: 'POST',
    body: ids && ids.length ? { ids } : {},
  });
