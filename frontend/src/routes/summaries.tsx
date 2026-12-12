import { createFileRoute, redirect } from '@tanstack/react-router'

/** The page was renamed; keep old links and bookmarks working. */
export const Route = createFileRoute('/summaries')({
  beforeLoad: () => {
    throw redirect({ to: '/review' })
  },
})
