/**
 * F12-h: the owner finalises the legal pages here, in one place (docs/frontend.md → "Legal pages
 * (F12-h)"). Before go-live: set `LEGAL_DRAFT` to `false`, `LEGAL_CONTACT` to the real contact,
 * `LEGAL_LAST_UPDATED` to the date of the final texts, and build with `VITE_LEGAL_FINAL=1` so
 * `npm run check:dist` refuses a build that still carries the contact placeholder.
 */

/** Shows "Draft: not legal advice and not reviewed. Replace before go-live." on every page. */
export const LEGAL_DRAFT: boolean = true;

/** ISO date of the last change of the texts; shown as "Last updated: 1 Dec 2026". */
export const LEGAL_LAST_UPDATED = '2026-12-01';

/** The contact channel of the legal pages (D-F12-7: chosen by the owner). */
export const LEGAL_CONTACT: string = '[contact e-mail to be set by the owner]';
