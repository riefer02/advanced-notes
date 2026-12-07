import { apiRequest } from './core'

export const NOTE_PERMISSIONS = {
  'notes:read': 'Read notes, including archived notes and Trash',
  'notes:create': 'Create notes',
  'notes:update': 'Edit notes',
  'notes:delete': 'Move notes to Trash and restore them',
} as const

export type NoteScope = keyof typeof NOTE_PERMISSIONS
export type TokenLifetime = 7 | 30 | 90

export interface PersonalToken {
  id: string
  label: string
  hint: string
  scopes: NoteScope[]
  created_at: string
  expires_at: string
  revoked_at: string | null
  last_used_at: string | null
}

export interface IssueTokenInput {
  label: string
  scopes: NoteScope[]
  expires_in_days: TokenLifetime
}

interface ReverificationHint {
  clerk_error: {
    type: 'forbidden'
    reason: 'reverification-error'
  }
}

const TOKEN_PATH = '/api/integrations/tokens'

export function fetchMcpTokens(authToken: string) {
  return apiRequest<{ resource: string | null; can_create: boolean; tokens: PersonalToken[] }>(
    'GET',
    TOKEN_PATH,
    { authToken }
  )
}

export function issueMcpToken(body: IssueTokenInput, authToken: string) {
  return apiRequest<{ token: PersonalToken; secret: string } | ReverificationHint>(
    'POST',
    TOKEN_PATH,
    {
      body,
      authToken,
      allowReverification: true,
    }
  )
}

export function revokeMcpToken(tokenId: string, authToken: string) {
  return apiRequest<void>('DELETE', TOKEN_PATH + '/' + encodeURIComponent(tokenId), { authToken })
}
