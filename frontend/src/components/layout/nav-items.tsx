import { LayoutDashboard, Library, Settings, Sparkles, type LucideIcon } from 'lucide-react'

export type NavItem = {
  to: '/dashboard' | '/review' | '/library' | '/settings'
  label: string
  icon: LucideIcon
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/dashboard', label: 'Today', icon: LayoutDashboard },
  { to: '/review', label: 'Review', icon: Sparkles },
  { to: '/library', label: 'Library', icon: Library },
  { to: '/settings', label: 'Settings', icon: Settings },
]

/**
 * Routes that still use the app shell even when they are not in the sidebar.
 * These stay reachable from Today, Settings, the command palette, or a deep link.
 */
export const APP_ROUTES: { to: string; label: string }[] = [
  ...NAV_ITEMS.map(({ to, label }) => ({ to, label })),
  { to: '/notes', label: 'Notes' },
  { to: '/todos', label: 'Todos' },
  { to: '/meals', label: 'Meals' },
  { to: '/vinyl', label: 'Vinyl' },
  { to: '/friends', label: 'Shared spaces' },
  { to: '/feedback', label: 'Feedback' },
]
