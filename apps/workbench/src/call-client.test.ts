import { describe, expect, it } from 'vitest';
import { credentialsFromHash, invitation } from './call-client';

describe('private room invitations', () => {
  const room = 'a'.repeat(22), token = 'b'.repeat(43);
  it('keeps the capability in the fragment, away from HTTP paths and queries', () => {
    const link = new URL(invitation(room, token));
    expect(link.search).toBe('');
    expect(link.pathname).not.toContain(token);
    expect(credentialsFromHash(link.hash)).toEqual({ room, token });
  });
  it('does not accept arbitrary paths, truncated tokens or extra parameters', () => {
    for (const hash of ['#call', `#call/${room}~short`, `#call/${room}~${token}?role=host`, '#call/../../secret'])
      expect(credentialsFromHash(hash)).toBeNull();
  });
});
