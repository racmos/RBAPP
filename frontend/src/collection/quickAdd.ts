import { readStorage, writeStorage } from '@/lib/storage';

/** The add dialog's last choices, for this browser session only (never in the URL). */
export const QUICK_ADD_KEY = 'rb_quick_add_v1';

/** Condition and language are required when adding (feedback 2026-12-10 S11): these first. */
export const DEFAULT_CONDITION = 'NM';
export const DEFAULT_LANGUAGE = 'English';

/**
 * What the next card is added with. The location is not kept: the dialog opens on the user's
 * default location every time (S11).
 */
export type QuickAddChoices = {
  foil: boolean;
  qty: number;
  condition: string;
  language: string;
  purchase_price: number | null;
  selling: boolean;
};

export const DEFAULT_CHOICES: QuickAddChoices = {
  foil: false,
  qty: 1,
  condition: DEFAULT_CONDITION,
  language: DEFAULT_LANGUAGE,
  purchase_price: null,
  selling: false,
};

const text = (value: unknown, fallback: string): string =>
  typeof value === 'string' && value !== '' ? value : fallback;

/** Reads the stored choices; anything unreadable or out of range falls back to its default. */
export function readChoices(): QuickAddChoices {
  const raw = readStorage(QUICK_ADD_KEY, 'session');
  if (!raw) return DEFAULT_CHOICES;
  let stored: unknown;
  try {
    stored = JSON.parse(raw);
  } catch {
    return DEFAULT_CHOICES;
  }
  if (typeof stored !== 'object' || stored === null) return DEFAULT_CHOICES;
  const value = stored as Record<string, unknown>;
  const { qty, purchase_price: price } = value;
  return {
    foil: value.foil === true,
    qty: typeof qty === 'number' && Number.isInteger(qty) && qty >= 1 && qty <= 9999 ? qty : 1,
    condition: text(value.condition, DEFAULT_CONDITION),
    language: text(value.language, DEFAULT_LANGUAGE),
    purchase_price:
      typeof price === 'number' && Number.isFinite(price) && price >= 0 ? price : null,
    selling: value.selling === true,
  };
}

export function writeChoices(choices: QuickAddChoices): void {
  writeStorage(QUICK_ADD_KEY, JSON.stringify(choices), 'session');
}
