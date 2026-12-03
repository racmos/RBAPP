import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { axe } from 'vitest-axe';
import { clearToasts } from '@/components/ui/toastStore';
import { exportCsv } from '@/test/fixtures/collection';
import type { ImportPreview, ImportResult } from '@/api/types';
import { API, NO_PREFS, failure, ok, signedInSession } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderApp } from '@/test/renderApp';
import { EXAMPLE_CSV, EXAMPLE_FILE_NAME, RBAPP_HEADER } from './importExample';

const LONG = { timeout: 10000 };
const ONLY_OK_HINT =
  'Only rows without warnings or errors are loaded; fix the others with the suggested id or name and upload the file again (rows already loaded are skipped).';
const MB2 = 2 * 1024 * 1024;

type Sent = { path: string; body: Record<string, unknown> };
const sent: Sent[] = [];

beforeEach(() => {
  clearToasts();
  sent.length = 0;
  server.use(http.get(`${API}/auth/session`, () => signedInSession(NO_PREFS)));
  server.events.on('request:start', async ({ request }) => {
    const path = new URL(request.url).pathname.replace(API, '');
    if (!path.startsWith('/collection/import')) return;
    sent.push({ path, body: (await request.clone().json()) as Record<string, unknown> });
  });
});

afterEach(() => {
  server.events.removeAllListeners();
  vi.restoreAllMocks();
});

async function openWizard(width = 1280) {
  const rendered = await renderApp({ path: '/collection/import', width });
  expect(await screen.findByRole('heading', { name: 'Import collection' }, LONG)).toBeVisible();
  return rendered;
}

const current = () =>
  within(screen.getByRole('list', { name: 'Import collection' }))
    .getAllByRole('listitem')
    .find((item) => item.getAttribute('aria-current') === 'step');

async function pasteAndReview(text = exportCsv) {
  await userEvent.click(screen.getByRole('textbox', { name: 'Or paste the content here' }));
  await userEvent.paste(text);
  await userEvent.click(screen.getByRole('button', { name: 'Review' }));
  await screen.findByText(
    'OK: 1 · With warnings: 1 · With errors: 1 · Distinct cards: 2',
    {},
    LONG,
  );
}

async function toModeStep() {
  await pasteAndReview();
  await userEvent.click(screen.getByRole('button', { name: 'Next' }));
  await screen.findByRole('group', { name: 'Mode' });
}

describe('ImportWizard step 1 (F3-i S2)', () => {
  it('has four steps, the first one current, and the RBAPP hint', async () => {
    await openWizard();
    const steps = within(screen.getByRole('list', { name: 'Import collection' })).getAllByRole(
      'listitem',
    );
    expect(steps.map((step) => step.textContent)).toEqual(['1File', '2Review', '3Mode', '4Result']);
    expect(current()).toHaveTextContent('File');
    expect(screen.getByLabelText('CSV file in RBAPP format')).toHaveAttribute('accept', '.csv');
    expect(
      screen.getByText(
        'For now only the RBAPP format is supported (the one "Export" creates). The columns may be separated by commas (,) or semicolons (;).',
      ),
    ).toBeVisible();
  }, 15000);

  it('sends the pasted text to the preview', async () => {
    await openWizard();
    await pasteAndReview();
    expect(sent).toEqual([{ path: '/collection/import/preview', body: { text: exportCsv } }]);
    expect(current()).toHaveTextContent('Review');
  }, 20000);

  it('reads a chosen file as text and sends it', async () => {
    await openWizard();
    const file = new File([exportCsv], 'mine.csv', { type: 'text/csv' });
    await userEvent.upload(screen.getByLabelText('CSV file in RBAPP format'), file);
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    await screen.findByText(/OK: 1/, {}, LONG);
    expect(sent).toEqual([{ path: '/collection/import/preview', body: { text: exportCsv } }]);
  }, 20000);

  it('checks for nothing to send and for a file over 2 MB before asking the server', async () => {
    await openWizard();
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Choose a file or paste the content.',
    );
    const big = new File(['x'], 'big.csv', { type: 'text/csv' });
    Object.defineProperty(big, 'size', { value: MB2 + 1 });
    await userEvent.upload(screen.getByLabelText('CSV file in RBAPP format'), big);
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The file is larger than 2 MB.');
    expect(sent).toEqual([]);
    expect(current()).toHaveTextContent('File');
  }, 20000);

  it('shows import_format_unknown on the first step', async () => {
    server.use(
      http.post(`${API}/collection/import/preview`, () =>
        failure(400, { error: 'Validation Error', code: 'import_format_unknown' }),
      ),
    );
    await openWizard();
    await userEvent.click(screen.getByRole('textbox', { name: 'Or paste the content here' }));
    await userEvent.paste('name;qty\nAyla;1');
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    expect(await screen.findByRole('alert', {}, LONG)).toHaveTextContent(
      "The file format is not recognised. Use the RBAPP format (the app's export).",
    );
    expect(current()).toHaveTextContent('File');
  }, 20000);
});

describe('ImportWizard example file (F5-n S1)', () => {
  const saved: { name: string; href: string }[] = [];
  const blobs: Blob[] = [];
  const requests: string[] = [];
  const fixture = readFileSync(
    resolve(process.cwd(), '..', 'tests/fixtures/collection_import_example.csv'),
    'utf8',
  );

  beforeAll(() => {
    // jsdom has no object URLs (as in ExportDialog.test.tsx).
    URL.createObjectURL = vi.fn((blob: Blob) => {
      blobs.push(blob);
      return `blob:example/${blobs.length}`;
    });
    URL.revokeObjectURL = vi.fn();
  });

  beforeEach(() => {
    saved.length = 0;
    blobs.length = 0;
    requests.length = 0;
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push({ name: this.download, href: this.href });
    });
  });

  afterEach(() => window.dispatchEvent(new Event('online')));

  const record = () =>
    server.events.on('request:start', ({ request }) => {
      requests.push(new URL(request.url).pathname);
    });

  it('the constant is the backend fixture, with the BOM and the export header', () => {
    expect(EXAMPLE_CSV).toBe(fixture);
    expect(EXAMPLE_CSV.startsWith('\ufeff')).toBe(true);
    const lines = EXAMPLE_CSV.slice(1).split('\n');
    expect(lines[0]).toBe(RBAPP_HEADER.join(','));
    expect(lines[0]).toBe(
      'set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,sell_qty,sell_price',
    );
    expect(lines).toHaveLength(8);
  });

  it('saves the example CSV built in the browser, with no request', async () => {
    await openWizard();
    expect(
      screen.getByText(
        'The example file shows the columns with a few cards; open it in a spreadsheet or a text editor.',
      ),
    ).toBeVisible();
    record();
    const button = screen.getByRole('button', { name: 'Download example file' });
    expect(button).toHaveAccessibleDescription(
      'The example file shows the columns with a few cards; open it in a spreadsheet or a text editor.',
    );
    await userEvent.click(button);
    expect(saved).toEqual([{ name: EXAMPLE_FILE_NAME, href: 'blob:example/1' }]);
    expect(EXAMPLE_FILE_NAME).toBe('rift-manager-collection-example.csv');
    expect(blobs[0].type).toBe('text/csv;charset=utf-8');
    const bytes = new Uint8Array(await blobs[0].arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes)).toBe(fixture);
    expect(requests).toEqual([]);
    expect(document.querySelector('a[download]')).toBeNull();
    expect(current()).toHaveTextContent('File');
  }, 15000);

  it('works from the keyboard and offline', async () => {
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    await openWizard(390);
    record();
    const button = screen.getByRole('button', { name: 'Download example file' });
    expect(button).toBeEnabled();
    button.focus();
    await userEvent.keyboard('{Enter}');
    expect(saved).toEqual([
      { name: 'rift-manager-collection-example.csv', href: 'blob:example/1' },
    ]);
    expect(requests).toEqual([]);
  }, 15000);
});

describe('ImportWizard review (F3-i S2)', () => {
  it('lists every row with its status, card and joined reasons', async () => {
    await openWizard();
    await pasteAndReview();
    expect(screen.getByText(ONLY_OK_HINT)).toBeVisible();
    const table = screen.getByRole('table', { name: 'Review' });
    const headers = within(table)
      .getAllByRole('columnheader')
      .map((cell) => cell.textContent);
    expect(headers).toEqual(expect.arrayContaining(['Line', 'Status', 'Card', 'Reasons']));
    const ayla = within(table).getByRole('row', { name: /Ayla/ });
    expect(within(ayla).getByText('OK')).toBeVisible();
    expect(within(ayla).getByText('OGN · #79')).toBeVisible();
    expect(within(ayla).getByText('0.80 €')).toBeVisible();
    const ember = within(table).getByRole('row', { name: /Ember Wisp/ });
    expect(within(ember).getByText('Warning')).toBeVisible();
    expect(
      within(ember).getByText(
        'The name does not match the card of this code; the row is not loaded. Unknown condition; the row is not loaded.',
      ),
    ).toBeVisible();
    const missing = within(table).getByRole('row', { name: /XXX · #999/ });
    expect(within(missing).getByText('Error')).toBeVisible();
    expect(within(missing).getByText('The card is not in the catalog.')).toBeVisible();
  }, 20000);

  it('filters the rows by status', async () => {
    await openWizard();
    await pasteAndReview();
    const table = screen.getByRole('table', { name: 'Review' });
    await userEvent.click(screen.getByRole('radio', { name: 'Error' }));
    expect(within(table).queryByRole('row', { name: /Ayla/ })).toBeNull();
    expect(within(table).getByRole('row', { name: /XXX · #999/ })).toBeVisible();
    await userEvent.click(screen.getByRole('radio', { name: 'Warning' }));
    expect(within(table).getByRole('row', { name: /Ember Wisp/ })).toBeVisible();
    expect(within(table).queryByRole('row', { name: /XXX/ })).toBeNull();
    await userEvent.click(screen.getByRole('radio', { name: 'All' }));
    expect(within(table).getAllByRole('row')).toHaveLength(4);
  }, 20000);

  it('goes back to the first step keeping the text', async () => {
    await openWizard();
    await pasteAndReview();
    await userEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByRole('textbox', { name: 'Or paste the content here' })).toHaveValue(
      exportCsv,
    );
    expect(current()).toHaveTextContent('File');
  }, 20000);
});

describe('ImportWizard commit (F3-i S2, S4)', () => {
  it('adds by default, shows the result and refreshes the collection queries', async () => {
    const { queryClient, where } = await openWizard();
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
    await toModeStep();
    expect(current()).toHaveTextContent('Mode');
    expect(screen.getByRole('radio', { name: 'Add to my collection' })).toBeChecked();
    expect(screen.getByText('Adds the copies; identical lines are merged.')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Import' }));
    expect(
      await screen.findByText('Created: 2 · Merged: 0 · Cards replaced: 0 · Skipped: 1', {}, LONG),
    ).toBeVisible();
    expect(current()).toHaveTextContent('Result');
    expect(sent[1]).toEqual({
      path: '/collection/import/commit',
      body: { preview_id: 'prev-1', mode: 'add' },
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['collection'] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['cards'] });

    await userEvent.click(screen.getByRole('button', { name: 'Import another file' }));
    expect(current()).toHaveTextContent('File');
    expect(screen.getByRole('textbox', { name: 'Or paste the content here' })).toHaveValue('');

    await toModeStep();
    await userEvent.click(screen.getByRole('button', { name: 'Import' }));
    await userEvent.click(await screen.findByRole('link', { name: 'Go to the collection' }, LONG));
    await waitFor(() => expect(where()).toBe('/collection'));
  }, 30000);

  it('replace asks first, with the number of cards, and sends the mode', async () => {
    await openWizard();
    await toModeStep();
    await userEvent.click(screen.getByRole('radio', { name: 'Replace these cards' }));
    expect(
      screen.getByText(
        "For each card loaded from the file your current lines of that card are deleted and the file's lines are added. The rest of your collection does not change.",
      ),
    ).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Import' }));
    let confirm = await screen.findByRole('dialog', { name: 'Replace these cards' });
    expect(within(confirm).getByText('Replace 2 cards in your collection?')).toBeVisible();
    await userEvent.click(within(confirm).getByRole('button', { name: 'Cancel' }));
    expect(sent.filter((one) => one.path.endsWith('/commit'))).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'Import' }));
    confirm = await screen.findByRole('dialog', { name: 'Replace these cards' });
    await userEvent.click(within(confirm).getByRole('button', { name: 'Import' }));
    expect(
      await screen.findByText('Created: 2 · Merged: 0 · Cards replaced: 2 · Skipped: 1', {}, LONG),
    ).toBeVisible();
    expect(sent[1].body).toEqual({ preview_id: 'prev-1', mode: 'replace' });
  }, 30000);

  it('an expired preview goes back to the first step with the reason', async () => {
    server.use(
      http.post(`${API}/collection/import/commit`, () =>
        failure(410, { error: 'Gone', code: 'import_expired' }),
      ),
    );
    await openWizard();
    await toModeStep();
    await userEvent.click(screen.getByRole('button', { name: 'Import' }));
    expect(await screen.findByRole('alert', {}, LONG)).toHaveTextContent(
      'The preview expired. Upload the file again.',
    );
    expect(current()).toHaveTextContent('File');
  }, 25000);
});

describe('ImportWizard entry points and states (F3-i S2-S3)', () => {
  it('the collection toolbar links to the wizard', async () => {
    const { where } = await renderApp({ path: '/collection', width: 1280 });
    await userEvent.click(await screen.findByRole('link', { name: 'Import' }, LONG));
    await waitFor(() => expect(where()).toBe('/collection/import'));
    expect(await screen.findByRole('heading', { name: 'Import collection' }, LONG)).toBeVisible();
  }, 20000);

  it('offline: says why and disables the actions', async () => {
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
    await openWizard(390);
    expect(screen.getByText('You need a connection to make changes.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Review' })).toBeDisabled();
    expect(screen.getByLabelText('CSV file in RBAPP format')).toBeDisabled();
    expect(screen.getByRole('textbox', { name: 'Or paste the content here' })).toBeDisabled();
  }, 15000);

  it('marks the busy preview button', async () => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.post(`${API}/collection/import/preview`, async () => {
        await gate;
        return failure(400, { code: 'import_format_unknown' });
      }),
    );
    await openWizard();
    await userEvent.click(screen.getByRole('textbox', { name: 'Or paste the content here' }));
    await userEvent.paste('x');
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Review' })).toHaveAttribute('aria-busy', 'true'),
    );
    release();
    await screen.findByRole('alert', {}, LONG);
  }, 20000);
});

describe.each([390, 1280, 1700])('ImportWizard layout at %i px (F3-i S3)', (width) => {
  it('shows the review as a list on a phone and as a table from 860 px; axe clean', async () => {
    const { container } = await openWizard(width);
    expect(await axe(container)).toHaveNoViolations();
    await pasteAndReview();
    if (width < 860) {
      expect(screen.queryByRole('table', { name: 'Review' })).toBeNull();
      const list = screen.getByRole('list', { name: 'Review' });
      expect(within(list).getAllByRole('listitem')).toHaveLength(3);
      expect(within(list).getByText('The card is not in the catalog.')).toBeVisible();
    } else {
      expect(screen.getByRole('table', { name: 'Review' })).toBeVisible();
    }
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await screen.findByRole('group', { name: 'Mode' });
    expect(await axe(container)).toHaveNoViolations();
  }, 30000);
});

/** Owner request 2026-12-03: only OK rows load; result file with CHARGED and suggestions. */
const blank = {
  foil: false,
  qty: 1,
  condition: null,
  language: null,
  purchase_price: null,
  selling: false,
  sell_qty: 0,
  sell_price: null,
};
const mixedPreview: ImportPreview = {
  preview_id: 'prev-9',
  format: 'rbapp',
  rows: [
    {
      ...blank,
      line: 2,
      status: 'ok',
      reason_codes: [],
      set_id: 'OGN',
      card_id: '35',
      similar_id: '',
      similar_name: '',
    },
    {
      ...blank,
      line: 3,
      status: 'warning',
      reason_codes: ['name_mismatch'],
      set_id: 'OGN',
      card_id: '66',
      similar_id: '',
      similar_name: 'Ahri, Alluring',
    },
    {
      ...blank,
      line: 4,
      status: 'error',
      reason_codes: ['card_not_found'],
      set_id: 'OGN',
      card_id: '999',
      similar_id: '66',
      similar_name: 'Ahri, Alluring',
    },
    {
      ...blank,
      line: 5,
      status: 'skipped',
      reason_codes: ['already_charged'],
      set_id: 'OGN',
      card_id: '4',
      similar_id: '',
      similar_name: '',
    },
  ],
  summary: { total: 4, ok: 1, warning: 1, error: 1, skipped: 1, will_load: 1, printings: 1 },
};
const RESULT_TEXT =
  '﻿set_id,card_id,name,foil,qty,condition,language,purchase_price,selling,sell_qty,sell_price,charged,similar_id,similar_name,reason\n' +
  'OGN,35,"Vayne, Hunter",N,1,,,,,,,S,,,\n';
const mixedResult: ImportResult = {
  created: 1,
  merged: 0,
  replaced: 0,
  skipped: 3,
  charged: 1,
  not_charged: 2,
  already_charged: 1,
  rows: [
    { line: 2, charged: 'S', reason_codes: [], similar_id: '', similar_name: '' },
    {
      line: 3,
      charged: 'N',
      reason_codes: ['name_mismatch'],
      similar_id: '',
      similar_name: 'Ahri, Alluring',
    },
    {
      line: 4,
      charged: 'N',
      reason_codes: ['card_not_found'],
      similar_id: '66',
      similar_name: 'Ahri, Alluring',
    },
    { line: 5, charged: 'S', reason_codes: ['already_charged'], similar_id: '', similar_name: '' },
  ],
  result_file: { name: 'rbapp_import_result_20261203101500.csv', text: RESULT_TEXT },
};

describe('ImportWizard result file and suggestions (owner request 2026-12-03)', () => {
  const saved: { name: string; href: string }[] = [];
  const blobs: Blob[] = [];

  beforeAll(() => {
    URL.createObjectURL = vi.fn((blob: Blob) => {
      blobs.push(blob);
      return `blob:result/${blobs.length}`;
    });
    URL.revokeObjectURL = vi.fn();
  });

  beforeEach(() => {
    saved.length = 0;
    blobs.length = 0;
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      saved.push({ name: this.download, href: this.href });
    });
  });

  const useMixed = (preview = mixedPreview, result = mixedResult) =>
    server.use(
      http.post(`${API}/collection/import/preview`, () => ok(preview)),
      http.post(`${API}/collection/import/commit`, () => ok(result)),
    );

  async function review() {
    await userEvent.click(screen.getByRole('textbox', { name: 'Or paste the content here' }));
    await userEvent.paste(exportCsv);
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    await screen.findByText(
      'OK: 1 · With warnings: 1 · With errors: 1 · Already loaded: 1 · Distinct cards: 1',
      {},
      LONG,
    );
  }

  it('the review table says which rows would load and shows the suggestions', async () => {
    useMixed();
    await openWizard();
    await review();
    expect(screen.getByText(ONLY_OK_HINT)).toBeVisible();
    const table = screen.getByRole('table', { name: 'Review' });
    const headers = within(table)
      .getAllByRole('columnheader')
      .map((cell) => cell.textContent);
    expect(headers).toEqual(expect.arrayContaining(['Charged', 'Similar id', 'Similar name']));
    const okRow = within(table).getByRole('row', { name: /OGN · #35/ });
    expect(within(okRow).getByText('S')).toBeVisible();
    const typo = within(table).getByRole('row', { name: /OGN · #66/ });
    expect(within(typo).getByText('N')).toBeVisible();
    expect(within(typo).getByText('Ahri, Alluring')).toBeVisible();
    const missing = within(table).getByRole('row', { name: /OGN · #999/ });
    expect(within(missing).getByText('66')).toBeVisible();
    expect(within(missing).getByText('Ahri, Alluring')).toBeVisible();
    const skipped = within(table).getByRole('row', { name: /OGN · #4\b/ });
    expect(within(skipped).getByText('Already loaded')).toBeVisible();
    expect(within(skipped).getByText('Loaded by an earlier import; skipped.')).toBeVisible();
    expect(within(skipped).getByText('S')).toBeVisible();
    await userEvent.click(screen.getByRole('radio', { name: 'Already loaded' }));
    expect(within(table).getAllByRole('row')).toHaveLength(2);
  }, 20000);

  it('the phone list shows the suggestion of a row', async () => {
    useMixed();
    await openWizard(390);
    await review();
    const list = screen.getByRole('list', { name: 'Review' });
    expect(within(list).getByText('Suggested: #66 · Ahri, Alluring')).toBeVisible();
    expect(within(list).getByText('Suggested: Ahri, Alluring')).toBeVisible();
  }, 20000);

  it('after the commit says what loaded and saves the result file from the keyboard', async () => {
    useMixed();
    await openWizard();
    await review();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Import' }));
    expect(await screen.findByText('Loaded 1 row, not loaded 2.', {}, LONG)).toBeVisible();
    expect(screen.getByText('1 row was already loaded and was skipped.')).toBeVisible();
    const button = screen.getByRole('button', { name: 'Download result file' });
    expect(button).toHaveAccessibleDescription(
      'The file lists every row with charged S or N and a suggested id or name for the rows that did not load. Fix those rows and upload the whole file again.',
    );
    button.focus();
    await userEvent.keyboard('{Enter}');
    expect(saved).toEqual([
      { name: 'rbapp_import_result_20261203101500.csv', href: 'blob:result/1' },
    ]);
    expect(blobs[0].type).toBe('text/csv;charset=utf-8');
    const bytes = new Uint8Array(await blobs[0].arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    expect(new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes)).toBe(RESULT_TEXT);
  }, 30000);

  it('a file where no row loads can still be committed for its result file', async () => {
    const none: ImportPreview = {
      ...mixedPreview,
      rows: mixedPreview.rows.filter((row) => row.status === 'error'),
      summary: { total: 1, ok: 0, warning: 0, error: 1, skipped: 0, will_load: 0, printings: 0 },
    };
    useMixed(none, {
      ...mixedResult,
      created: 0,
      skipped: 1,
      charged: 0,
      not_charged: 1,
      already_charged: 0,
    });
    await openWizard();
    await userEvent.click(screen.getByRole('textbox', { name: 'Or paste the content here' }));
    await userEvent.paste(exportCsv);
    await userEvent.click(screen.getByRole('button', { name: 'Review' }));
    expect(
      await screen.findByText(
        'No row will be loaded. Continue to get the result file with the suggestions.',
        {},
        LONG,
      ),
    ).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Import' }));
    expect(await screen.findByText('Loaded 0 rows, not loaded 1.', {}, LONG)).toBeVisible();
    expect(screen.queryByText(/already loaded and/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Download result file' })).toBeEnabled();
  }, 30000);

  it.each([390, 1280])(
    'is axe clean in review and result at %i px',
    async (width) => {
      useMixed();
      const { container } = await openWizard(width);
      await review();
      expect(await axe(container)).toHaveNoViolations();
      await userEvent.click(screen.getByRole('button', { name: 'Next' }));
      await userEvent.click(await screen.findByRole('button', { name: 'Import' }));
      await screen.findByRole('button', { name: 'Download result file' }, LONG);
      expect(await axe(container)).toHaveNoViolations();
    },
    30000,
  );
});
