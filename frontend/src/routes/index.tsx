import { createFileRoute, Link, useNavigate } from '@tanstack/react-router'
import { SignInButton, useAuth } from '@clerk/clerk-react'
import { useEffect } from 'react'
import { Button } from '@/components/ui/button'
import { CopyForAiButton } from '@/components/CopyForAiButton'

export const Route = createFileRoute('/')({
  component: LandingPage,
})

function LandingPage() {
  const { isSignedIn, isLoaded } = useAuth()
  const navigate = useNavigate()

  useEffect(() => {
    if (isLoaded && isSignedIn) {
      navigate({ to: '/dashboard' })
    }
  }, [isLoaded, isSignedIn, navigate])

  // Keep the marketing shell visible while Clerk loads; only the signed-in
  // redirect waits for auth. A blank first paint is worse than a brief skeleton.
  if (isLoaded && isSignedIn) {
    return null
  }

  return (
    <div className="from-brand-soft/70 via-background to-domain-vinyl/10 min-h-screen bg-linear-to-br">
      {/* Header */}
      <header className="border-line bg-surface/80 sticky top-0 z-10 border-b backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex h-14 items-center justify-between">
            <div className="flex items-center">
              <h1 className="from-brand to-domain-vinyl flex items-center gap-2 bg-linear-to-r bg-clip-text text-2xl font-bold tracking-[-0.02em] text-transparent">
                Chisos
              </h1>
            </div>
            <div className="flex items-center gap-4">
              {isLoaded ? (
                <>
                  <SignInButton mode="modal">
                    <Button variant="ghost">Sign In</Button>
                  </SignInButton>
                  <Link to="/sign-up/$">
                    <Button>Get Started</Button>
                  </Link>
                </>
              ) : (
                <div className="bg-surface-muted h-8 w-36 animate-pulse rounded-md" aria-hidden />
              )}
            </div>
          </div>
        </div>
      </header>

      <main>
        {/* Hero Section */}
        <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-20">
          <div className="text-center space-y-8">
            <h2 className="text-ink text-5xl leading-tight font-bold tracking-[-0.03em] md:text-6xl">
              Ask your life
              <span className="from-brand to-domain-vinyl block bg-linear-to-r bg-clip-text text-transparent">
                a question.
              </span>
            </h2>

            <p className="text-ink-muted mx-auto max-w-2xl text-xl leading-relaxed">
              Chisos remembers what you say, eat, listen to, and do — then answers with the exact
              moment it came from. Capture in seconds. Understand yourself later.
            </p>

            <div className="flex flex-col sm:flex-row gap-4 justify-center items-center pt-8">
              <Link to="/sign-up/$">
                <Button size="lg" className="h-auto px-8 py-4 text-lg shadow-lg hover:shadow-xl">
                  Get Started Free
                </Button>
              </Link>
              <a href="#how">
                <Button variant="outline" size="lg" className="text-lg px-8 py-4 h-auto border-2">
                  See how it works
                </Button>
              </a>
            </div>

            <div className="flex flex-col items-center gap-2 pt-4">
              <CopyForAiButton size="sm" />
              <p className="text-ink-subtle text-xs">
                Clean Markdown for ChatGPT, Claude, Cursor, or any agent.
              </p>
            </div>

            <div className="border-line bg-surface/70 mx-auto mt-10 max-w-2xl rounded-xl border p-4 text-left shadow-sm">
              <div className="flex items-center justify-between gap-2">
                <p className="text-ink-subtle text-[11px] font-medium tracking-[0.08em] uppercase">
                  You ask
                </p>
                <span className="border-line text-ink-subtle rounded-full border px-2 py-0.5 text-[10px]">
                  Example
                </span>
              </div>
              <p className="text-ink mt-1 text-[15px] font-medium">
                “What did I cook with chicken in February?”
              </p>
              <div className="border-line bg-surface-muted/50 mt-3 rounded-lg border p-3">
                <p className="text-ink-muted text-[13px] leading-6">
                  You cooked chicken three times: a roast on Feb 3, tacos on Feb 12, and a soup on
                  Feb 18. The soup note mentions using the leftover roast.
                </p>
                <div className="border-line mt-2 flex flex-wrap gap-2 border-t pt-2">
                  <span className="border-line bg-surface text-ink-subtle rounded-full border px-2 py-0.5 text-[10px]">
                    Feb 3 · dinner
                  </span>
                  <span className="border-line bg-surface text-ink-subtle rounded-full border px-2 py-0.5 text-[10px]">
                    Feb 12 · lunch
                  </span>
                  <span className="border-line bg-surface text-ink-subtle rounded-full border px-2 py-0.5 text-[10px]">
                    Feb 18 · dinner
                  </span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Core Features */}
        <section className="bg-surface border-line border-y py-20">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center mb-16">
              <h3 className="text-ink text-3xl font-bold tracking-[-0.025em]">Feed it your life</h3>
              <p className="text-ink-muted mx-auto mt-3 max-w-xl">
                Notes, meals, records, and tasks stop being separate apps. They become evidence you
                can ask questions about.
              </p>
            </div>

            <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-8">
              {/* Voice Notes */}
              <FeatureCard
                icon={
                  <svg
                    className="w-7 h-7"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M12 18.75a6 6 0 006-6v-1.5m-6 7.5a6 6 0 01-6-6v-1.5m6 7.5v3.75m-3.75 0h7.5M12 15.75a3 3 0 01-3-3V4.5a3 3 0 116 0v8.25a3 3 0 01-3 3z"
                    />
                  </svg>
                }
                title="Voice Notes & Transcription"
                description="Record your thoughts and get instant AI transcription powered by OpenAI gpt-transcribe. Automatic tagging, categorization, and smart organization."
                color="blue"
              />

              {/* AI Search & Summaries */}
              <FeatureCard
                icon={
                  <svg
                    className="w-7 h-7"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M9.813 15.904L9 18.75l-.813-2.846a4.5 4.5 0 00-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 003.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 003.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 00-3.09 3.09zM18.259 8.715L18 9.75l-.259-1.035a3.375 3.375 0 00-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 002.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 002.455 2.456L21.75 6l-1.036.259a3.375 3.375 0 00-2.455 2.456zM16.894 20.567L16.5 21.75l-.394-1.183a2.25 2.25 0 00-1.423-1.423L13.5 18.75l1.183-.394a2.25 2.25 0 001.423-1.423l.394-1.183.394 1.183a2.25 2.25 0 001.423 1.423l1.183.394-1.183.394a2.25 2.25 0 00-1.423 1.423z"
                    />
                  </svg>
                }
                title="AI Summaries & Search"
                description="Ask questions about your notes in plain English. Get AI-generated digests with key themes, action items, and cited sources."
                color="purple"
              />

              {/* Todos */}
              <FeatureCard
                icon={
                  <svg
                    className="w-7 h-7"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
                    />
                  </svg>
                }
                title="Smart Todos"
                description="AI automatically extracts tasks from your voice notes. Review suggestions or let them auto-accept — your to-do list builds itself."
                color="green"
              />

              {/* Meals */}
              <FeatureCard
                icon={
                  <svg
                    className="w-7 h-7"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M12 8.25v-1.5m0 1.5c-1.355 0-2.697.056-4.024.166C6.845 8.51 6 9.473 6 10.608v2.513m6-4.871c1.355 0 2.697.056 4.024.166C17.155 8.51 18 9.473 18 10.608v2.513M15 8.25v-1.5m-6 1.5v-1.5m12 9.75l-1.5.75a3.354 3.354 0 01-3 0 3.354 3.354 0 00-3 0 3.354 3.354 0 01-3 0 3.354 3.354 0 00-3 0 3.354 3.354 0 01-3 0L3 16.5m15-3.379a48.474 48.474 0 00-6-.371c-2.032 0-4.034.126-6 .371m12 0c.39.049.777.102 1.163.16 1.07.16 1.837 1.094 1.837 2.175v5.169c0 .621-.504 1.125-1.125 1.125H4.125A1.125 1.125 0 013 20.625v-5.17c0-1.08.768-2.014 1.837-2.174A47.78 47.78 0 016 13.12M12.265 3.11a.375.375 0 11-.53 0L12 2.845l.265.265zm-3 0a.375.375 0 11-.53 0L9 2.845l.265.265zm6 0a.375.375 0 11-.53 0L15 2.845l.265.265z"
                    />
                  </svg>
                }
                title="Meal Tracker"
                description="Log meals by voice — just say what you ate. Browse your food diary on a calendar, track eating habits over time."
                color="orange"
              />

              {/* Vinyl */}
              <FeatureCard
                icon={
                  <svg
                    className="w-7 h-7"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M9 9l10.5-3m0 6.553v3.75a2.25 2.25 0 01-1.632 2.163l-1.32.377a1.803 1.803 0 11-.99-3.467l2.31-.66a2.25 2.25 0 001.632-2.163zm0 0V2.25L9 5.25v10.303m0 0v3.75a2.25 2.25 0 01-1.632 2.163l-1.32.377a1.803 1.803 0 01-.99-3.467l2.31-.66A2.25 2.25 0 009 15.553z"
                    />
                  </svg>
                }
                title="Vinyl Collection"
                description="Catalog your records by snapping photos. AI extracts artist, album, label, and tracklist. Browse your collection in a visual grid."
                color="rose"
              />

              {/* Semantic Organization */}
              <FeatureCard
                icon={
                  <svg
                    className="w-7 h-7"
                    fill="none"
                    viewBox="0 0 24 24"
                    stroke="currentColor"
                    strokeWidth={1.5}
                  >
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607z"
                    />
                  </svg>
                }
                title="Semantic Search"
                description="Find anything across your notes, meals, and collection with meaning-based search. It understands what you meant, not just what you typed."
                color="teal"
              />
            </div>
          </div>
        </section>

        {/* How It Works */}
        <section id="how" className="py-20">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
            <div className="text-center mb-16">
              <h3 className="text-ink text-3xl font-bold tracking-[-0.025em]">
                One memory, analyzed
              </h3>
              <p className="text-ink-muted mt-3">Capture → ask → verify.</p>
            </div>

            <div className="grid md:grid-cols-3 gap-12 max-w-4xl mx-auto">
              <div className="text-center">
                <div className="bg-brand-soft text-brand mx-auto mb-4 flex size-12 items-center justify-center rounded-full text-xl font-bold">
                  1
                </div>
                <h4 className="text-ink mb-2 font-semibold">Capture</h4>
                <p className="text-ink-muted text-sm">
                  Say it, type it, or snap it. No folder, title, or tag decision required.
                </p>
              </div>

              <div className="text-center">
                <div className="bg-domain-vinyl/10 text-domain-vinyl mx-auto mb-4 flex size-12 items-center justify-center rounded-full text-xl font-bold">
                  2
                </div>
                <h4 className="text-ink mb-2 font-semibold">Ask</h4>
                <p className="text-ink-muted text-sm">
                  Ask a plain-English question about your life. Chisos finds the moments that answer
                  it.
                </p>
              </div>

              <div className="text-center">
                <div className="bg-positive-soft text-positive mx-auto mb-4 flex size-12 items-center justify-center rounded-full text-xl font-bold">
                  3
                </div>
                <h4 className="text-ink mb-2 font-semibold">Verify</h4>
                <p className="text-ink-muted text-sm">
                  Every answer links to the exact note, meal, or record behind it. Open the moment
                  and judge for yourself.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* CTA */}
        <section className="brand-gradient py-16">
          <div className="max-w-3xl mx-auto px-4 text-center">
            <h3 className="mb-4 text-3xl font-bold tracking-[-0.025em] text-white">
              Ready to ask your first question?
            </h3>
            <p className="mb-8 text-white/90">Start with one thought. No credit card required.</p>
            <Link to="/sign-up/$">
              <Button
                size="lg"
                className="text-brand-solid h-auto bg-white px-8 py-4 text-lg shadow-lg hover:bg-white/90 hover:shadow-xl"
              >
                Get Started Free
              </Button>
            </Link>
            <p className="mt-4 text-xs text-white/90">
              Free to start: 100 transcription minutes and 500 AI calls per month.
            </p>
          </div>
        </section>

        {/* Footer */}
        <footer className="bg-surface-muted border-line border-t py-8">
          <div className="text-ink-subtle mx-auto flex max-w-7xl flex-col items-center justify-between gap-3 px-4 text-center text-sm sm:flex-row sm:px-6 lg:px-8">
            <span>Chisos</span>
            <div className="flex items-center gap-4">
              <Link to="/privacy" className="hover:text-ink transition-colors">
                Privacy
              </Link>
              <Link to="/terms" className="hover:text-ink transition-colors">
                Terms
              </Link>
              <a
                href="mailto:me@andrewriefenstahl.com"
                className="hover:text-ink transition-colors"
              >
                Contact
              </a>
            </div>
          </div>
        </footer>
      </main>
    </div>
  )
}

const COLOR_MAP: Record<string, { iconBg: string; icon: string }> = {
  blue: { iconBg: 'bg-domain-notes/10', icon: 'text-domain-notes' },
  purple: { iconBg: 'bg-domain-vinyl/10', icon: 'text-domain-vinyl' },
  green: { iconBg: 'bg-positive-soft', icon: 'text-positive' },
  orange: { iconBg: 'bg-domain-meals/10', icon: 'text-domain-meals' },
  rose: { iconBg: 'bg-warning-soft', icon: 'text-warning' },
  teal: { iconBg: 'bg-domain-tasks/10', icon: 'text-domain-tasks' },
}

function FeatureCard({
  icon,
  title,
  description,
  color,
}: {
  icon: React.ReactNode
  title: string
  description: string
  color: string
}) {
  const colors = COLOR_MAP[color] ?? COLOR_MAP.blue
  return (
    <div className="border-line bg-surface hover:border-line-strong hover:shadow-lift rounded-xl border p-5 transition-[border-color,box-shadow,transform] duration-150 hover:-translate-y-0.5">
      <div
        className={`${colors.iconBg} ${colors.icon} mb-3 grid size-9 place-items-center rounded-lg`}
      >
        {icon}
      </div>
      <h4 className="text-ink mb-1.5 text-base font-semibold tracking-[-0.015em]">{title}</h4>
      <p className="text-ink-muted text-sm leading-relaxed">{description}</p>
    </div>
  )
}
