import path from 'path'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { tanstackRouter } from '@tanstack/router-plugin/vite'
import Sitemap from 'vite-plugin-sitemap'

// Routes that must never be crawled: authenticated app surfaces and auth flows.
const PRIVATE_PATHS = [
  '/dashboard',
  '/library',
  '/notes',
  '/summaries',
  '/todos',
  '/meals',
  '/vinyl',
  '/friends',
  '/settings',
  '/feedback',
  '/sign-in',
  '/sign-up',
  '/admin',
  '/design',
]

// Public HTML routes worth indexing. The SPA has one shell, so these are
// declared explicitly instead of relying on a dist-wide HTML scan.
const PUBLIC_ROUTES = ['/privacy', '/terms']

// Named AI crawlers get an explicit allow so an accidental wildcard block in
// the future does not silently remove Chisos from agent answers.
const AI_CRAWLERS = [
  'GPTBot',
  'OAI-SearchBot',
  'ChatGPT-User',
  'ClaudeBot',
  'Claude-User',
  'Claude-SearchBot',
  'anthropic-ai',
  'PerplexityBot',
  'Perplexity-User',
  'Google-Extended',
  'Applebot-Extended',
  'CCBot',
  'Amazonbot',
  'meta-externalagent',
  'DuckAssistBot',
]

// https://vitejs.dev/config/
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), '')

  if (command === 'build') {
    // A production bundle with these missing silently ships localhost or a
    // blank page. Fail the build instead.
    const required = ['VITE_API_URL', 'VITE_CLERK_PUBLISHABLE_KEY']
    const missing = required.filter((key) => !env[key])
    if (missing.length > 0) {
      throw new Error(`Missing required build environment variables: ${missing.join(', ')}`)
    }
  }

  return {
    plugins: [
      // TanStack Router plugin must come before React plugin
      tanstackRouter({
        target: 'react',
        autoCodeSplitting: true,
        routeFileIgnorePattern: '\\.test\\.[jt]sx?$',
      }),
      tailwindcss(),
      react(),
      Sitemap({
        // The public site canonicalizes to chisos.xyz. CI overrides this with
        // VITE_SITE_URL=http://localhost:5173 for build-only checks.
        hostname: env.VITE_SITE_URL || 'https://chisos.xyz',
        dynamicRoutes: PUBLIC_ROUTES,
        exclude: PRIVATE_PATHS,
        changefreq: 'monthly',
        robots: [
          {
            userAgent: '*',
            allow: ['/'],
            disallow: PRIVATE_PATHS,
          },
          ...AI_CRAWLERS.map((userAgent) => ({
            userAgent,
            allow: ['/'],
            disallow: PRIVATE_PATHS,
          })),
        ],
      }),
    ],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },
    server: {
      port: 5173,
    },
  }
})
