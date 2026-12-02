/**
 * The example deck shown as the placeholder of "Deck text" in "Import a deck" (F5-n S2): the
 * common text format of F5-e with real OGN cards of the catalog (legend Jinx, Fury/Chaos).
 * Byte-identical to `tests/fixtures/deck_import_example.txt`, which
 * `tests/test_deck_import_example.py` parses without a warning.
 */
export const DECK_IMPORT_EXAMPLE = [
  'Legend:',
  '1 Loose Cannon',
  '',
  'Champion:',
  '1 Jinx, Demolitionist',
  '',
  'MainDeck:',
  '3 Cleave',
  '3 Hextech Ray',
  '3 Gust',
  '3 Rebuke',
  '',
  'Battlefields:',
  '1 Altar to Unity',
  "1 Aspirant's Climb",
  '1 Back-Alley Bar',
  '',
  'Rune Pool:',
  '6 Fury Rune',
  '6 Chaos Rune',
  '',
  'Sideboard:',
  '1 Seal of Rage',
].join('\n');
