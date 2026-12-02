/**
 * The example file of the collection import (F5-n S1): built in the browser, no request.
 *
 * Written like `GET /collection/export` writes the RBAPP format
 * (`app/services/collection_export.py`: `BOM`, `RBAPP_HEADER`, comma, minimal quoting, `\n`,
 * `S`/`N`, `Y`/`N`, prices with two decimals). Card ids are the catalog's, without zero padding.
 * Byte-identical to `tests/fixtures/collection_import_example.csv`, which
 * `tests/test_collection_import_example.py` posts to the preview (every row OK).
 */
export const EXAMPLE_FILE_NAME = 'rift-manager-collection-example.csv';
export const EXAMPLE_MIME = 'text/csv;charset=utf-8';

/** `app/services/collection_export.py::RBAPP_HEADER`. */
export const RBAPP_HEADER = [
  'set_id',
  'card_id',
  'name',
  'foil',
  'qty',
  'condition',
  'language',
  'purchase_price',
  'selling',
  'sell_qty',
  'sell_price',
] as const;

const ROWS = [
  'OGN,66,"Ahri, Alluring",N,1,NM,English,12.50,N,0,',
  'OGN,35,"Vayne, Hunter",N,2,NM,English,,N,0,',
  'OGN,30,"Jinx, Demolitionist",N,1,EX,Spanish,,Y,1,8.00',
  'OGN,251,Loose Cannon,N,1,NM,English,4.00,N,0,',
  'OGN,4,Cleave,S,3,NM,English,,N,0,',
  'OGN,7,Fury Rune,N,12,,,,N,0,',
];

export const EXAMPLE_CSV = `\ufeff${[RBAPP_HEADER.join(','), ...ROWS].join('\n')}\n`;
