/** F12-h S2.2: the draft note is driven by one constant; the owner turns it off in one place. */
import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderApp } from '@/test/renderApp';

vi.mock('./legalConfig', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./legalConfig')>()),
  LEGAL_DRAFT: false,
  LEGAL_CONTACT: 'privacy@example.test',
}));

describe('Legal pages after the owner finalises them', () => {
  it('shows no draft note and the real contact when LEGAL_DRAFT is false', async () => {
    await renderApp({ path: '/legal/privacy', width: 1280 });
    await screen.findByRole('heading', { level: 1, name: 'Privacy notice' }, { timeout: 10000 });
    expect(screen.queryByText(/^Draft: not legal advice/)).toBeNull();
    expect(screen.getByRole('article').textContent).toContain('privacy@example.test');
    expect(screen.getByRole('article').textContent).not.toContain('[contact e-mail');
  }, 20000);
});
