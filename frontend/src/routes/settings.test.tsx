import { describe, it, expect, vi } from 'vitest'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

const searchState = vi.hoisted((): { current: { tab?: string } } => ({ current: {} }))
const navigate = vi.hoisted(() => vi.fn())

// Mock Clerk
vi.mock('@clerk/react', () => ({
  useAuth: () => ({ isLoaded: true, isSignedIn: true }),
  useClerk: () => ({ signOut: vi.fn() }),
}))

// Mock settings hooks
vi.mock('../hooks/useSettings', () => ({
  useUserSettings: () => ({
    data: { auto_accept_todos: false, transcription_languages: [] },
    isLoading: false,
  }),
  useUpdateUserSettings: () => ({ mutate: vi.fn(), isPending: false }),
}))

// Mock profile hooks
const mockProfile = {
  user_id: 'test-user',
  display_name: 'Test User',
  username: null,
  bio: null,
  discoverable: true,
  avatar_url: null,
}

vi.mock('../hooks/useProfile', () => ({
  useMyProfile: () => ({ data: mockProfile, isLoading: false }),
  useUpdateProfile: () => ({
    mutate: vi.fn(),
    isPending: false,
    isSuccess: false,
    isError: false,
    error: null,
    reset: vi.fn(),
  }),
  useUploadAvatar: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteAvatar: () => ({ mutate: vi.fn(), isPending: false }),
  useCheckUsername: () => ({ data: undefined, isFetching: false }),
}))

vi.mock('../components/theme/ThemeProvider', () => ({
  useTheme: () => ({ theme: 'light', setTheme: vi.fn() }),
}))

vi.mock('../hooks/useUsage', () => ({
  useUsage: () => ({ data: null, isLoading: false, error: null, refresh: vi.fn() }),
}))

// Mock image compression
vi.mock('../lib/image-compression', () => ({
  compressImage: vi.fn().mockResolvedValue({
    file: new File(['test'], 'test.jpg', { type: 'image/jpeg' }),
    originalSize: 100,
    compressedSize: 50,
  }),
}))

// Mock TanStack Router — createFileRoute returns the options plus URL state helpers.
vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (opts: { component: React.ComponentType }) => ({
    ...opts,
    useSearch: () => searchState.current,
  }),
  useNavigate: () => navigate,
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

// Import after mocks — Route.component is the SettingsPage function
import { Route } from './settings'

const SettingsPage = (Route as unknown as { component: React.ComponentType }).component

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <SettingsPage />
    </QueryClientProvider>
  )
}

describe('SettingsPage', () => {
  it('renders profile section heading by default', () => {
    searchState.current = {}
    renderPage()
    expect(screen.getByRole('heading', { name: 'Profile' })).toBeInTheDocument()
  })

  it('shows save button only when changes exist', () => {
    searchState.current = {}
    renderPage()

    // Initially no changes — save button should not be present
    expect(screen.queryByText('Save changes')).not.toBeInTheDocument()

    // Change the display name field
    const displayNameInput = screen.getByLabelText('Display name')
    fireEvent.change(displayNameInput, { target: { value: 'New Name' } })

    // Now save button should appear
    expect(screen.getByText('Save changes')).toBeInTheDocument()
  })

  it('keeps the active tab in the URL query', async () => {
    searchState.current = {}
    navigate.mockClear()
    renderPage()

    await userEvent.click(screen.getByRole('tab', { name: 'Preferences' }))

    expect(navigate).toHaveBeenCalledWith({
      to: '/settings',
      search: { tab: 'preferences' },
    })
  })

  it('opens the tab named in the URL', () => {
    searchState.current = { tab: 'preferences' }
    renderPage()

    expect(screen.getByRole('tab', { name: 'Preferences' })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.getByRole('heading', { name: 'Appearance' })).toBeInTheDocument()
  })
})
