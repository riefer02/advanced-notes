import { useEffect, useRef } from 'react'
import { useAuth, useClerk } from '@clerk/react'
import { useQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'

import { PageHeader } from '@/components/ui/page-header'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { getAccountSessionToken } from '../lib/account-session'
import { fetchMcpTokens } from '../lib/api/mcpTokens'
import { McpTokensCard } from '../components/McpTokensCard'
import { AccountSettings } from '../components/settings/AccountSettings'
import { PreferencesSettings } from '../components/settings/PreferencesSettings'
import { ProfileSettings } from '../components/settings/ProfileSettings'

const SETTINGS_TABS = [
  { id: 'profile', label: 'Profile' },
  { id: 'preferences', label: 'Preferences' },
  { id: 'integrations', label: 'Integrations' },
  { id: 'account', label: 'Account' },
] as const

type SettingsTab = (typeof SETTINGS_TABS)[number]['id']
type SettingsSearchTab = Exclude<SettingsTab, 'profile'>

interface SettingsSearch {
  tab?: SettingsSearchTab
}

export const Route = createFileRoute('/settings')({
  validateSearch: (search: Record<string, unknown>): SettingsSearch => ({
    tab:
      search.tab === 'preferences' || search.tab === 'integrations' || search.tab === 'account'
        ? search.tab
        : undefined,
  }),
  component: SettingsPage,
})

function SettingsPage() {
  const { tab } = Route.useSearch()
  const navigate = useNavigate()
  const scrollRef = useRef<HTMLDivElement>(null)
  const integrationsAvailable = useIntegrationsAvailable()
  const visibleTabs = SETTINGS_TABS.filter(
    (candidate) => candidate.id !== 'integrations' || integrationsAvailable
  )
  const activeTab: SettingsTab =
    tab && visibleTabs.some((candidate) => candidate.id === tab) ? tab : 'profile'
  const tabAvailable = !tab || visibleTabs.some((candidate) => candidate.id === tab)

  // If a hidden tab is still in the URL (for example an Integrations deep link
  // for an account without access), drop the stale parameter.
  useEffect(() => {
    if (!tabAvailable) {
      void navigate({ to: '/settings', search: {}, replace: true })
    }
  }, [navigate, tabAvailable])

  useEffect(() => {
    scrollRef.current?.scrollTo?.({ top: 0 })
  }, [activeTab])

  const setTab = (next: string) => {
    const value = next as SettingsTab
    void navigate({
      to: '/settings',
      search: value === 'profile' ? {} : { tab: value },
    })
  }

  return (
    <div ref={scrollRef} className="h-full overflow-y-auto">
      <div className="mx-auto max-w-3xl px-5 py-6 sm:px-8">
        <PageHeader title="Settings" description="Manage your profile, preferences, and account." />

        <Tabs value={activeTab} onValueChange={setTab} className="mt-5 gap-4">
          <TabsList variant="line" className="w-full justify-start">
            {visibleTabs.map(({ id, label }) => (
              <TabsTrigger
                key={id}
                value={id}
                className="flex-1 px-1.5 text-xs sm:flex-none sm:px-3 sm:text-sm"
              >
                {label}
              </TabsTrigger>
            ))}
          </TabsList>

          <TabsContent value="profile" forceMount hidden={activeTab !== 'profile'}>
            <ProfileSettings />
          </TabsContent>
          <TabsContent value="preferences" forceMount hidden={activeTab !== 'preferences'}>
            <PreferencesSettings />
          </TabsContent>
          {integrationsAvailable && (
            <TabsContent value="integrations" forceMount hidden={activeTab !== 'integrations'}>
              <div className="space-y-4">
                <McpTokensCard />
              </div>
            </TabsContent>
          )}
          <TabsContent value="account" forceMount hidden={activeTab !== 'account'}>
            <AccountSettings />
          </TabsContent>
        </Tabs>
      </div>
    </div>
  )
}

/**
 * Integrations are a pilot feature: only show the tab once the account has
 * access to personal tokens. Errors keep it visible so the card can retry.
 */
function useIntegrationsAvailable(): boolean {
  const { userId } = useAuth()
  const clerk = useClerk()
  const { data, isError } = useQuery({
    queryKey: ['mcp-personal-tokens', userId],
    queryFn: async () => {
      if (!userId) throw new Error('No account')
      return fetchMcpTokens(await getAccountSessionToken(clerk, userId))
    },
    enabled: Boolean(userId),
    retry: false,
  })

  if (!userId || isError || data === undefined) return true
  return Boolean(data.can_create || data.tokens.length)
}
