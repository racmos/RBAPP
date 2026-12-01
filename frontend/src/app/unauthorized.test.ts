/** FAUTH-7 and F12-h S2.10: a 401 sends the user to the sign-in screen, except on public screens. */
import { createMemoryRouter } from 'react-router';
import { describe, expect, it } from 'vitest';
import { createQueryClient } from './queryClient';
import { createUnauthorizedHandler } from './unauthorized';

const BASENAME = '/riftbound/app';

function setup(path: string) {
  const router = createMemoryRouter([{ path: '*', Component: () => null }], {
    initialEntries: [`${BASENAME}${path}`],
    basename: BASENAME,
  });
  const handler = createUnauthorizedHandler(router, createQueryClient());
  const where = () => router.state.location.pathname + router.state.location.search;
  return { handler, where };
}

describe('createUnauthorizedHandler', () => {
  it('sends a signed-in page to the sign-in screen with next', async () => {
    const { handler, where } = setup('/collection');
    handler();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(where()).toBe(`${BASENAME}/login?next=${encodeURIComponent(`${BASENAME}/collection`)}`);
  });

  it.each(['/login', '/register', '/legal/privacy', '/legal/terms', '/legal/about'])(
    'leaves the public screen %s alone',
    async (path) => {
      const { handler, where } = setup(path);
      handler();
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(where()).toBe(`${BASENAME}${path}`);
    },
  );
});
