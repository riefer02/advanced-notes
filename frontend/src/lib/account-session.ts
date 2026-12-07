import type { useClerk } from '@clerk/react'

/** Bind a request to the account that owns its state and cache. */
export async function getAccountSessionToken(
  clerk: ReturnType<typeof useClerk>,
  userId: string,
  skipCache = false
) {
  const session = clerk.session
  if (session?.user.id !== userId) throw new Error('Your signed-in account changed.')
  const token = await session.getToken({ skipCache })
  if (!token || clerk.session?.id !== session.id) throw new Error('Your session changed.')
  return token
}
