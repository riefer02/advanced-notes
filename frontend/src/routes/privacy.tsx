import { createFileRoute, Link } from '@tanstack/react-router'

export const Route = createFileRoute('/privacy')({
  component: PrivacyPage,
})

function PrivacyPage() {
  return (
    <main className="mx-auto max-w-2xl px-5 py-12 sm:px-8">
      <Link to="/" className="text-ink-subtle hover:text-ink text-sm">
        ← Chisos
      </Link>
      <h1 className="text-ink mt-6 text-3xl font-bold tracking-[-0.025em]">Privacy</h1>
      <p className="text-ink-subtle mt-2 text-sm">
        Last updated November 30, 2026. This page describes current behavior; it is not a legal
        contract.
      </p>

      <div className="text-ink-muted mt-8 space-y-6 text-[14px] leading-7">
        <section>
          <h2 className="text-ink text-[16px] font-semibold">What Chisos stores</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>
              Your account identity from Clerk: name, email, username, and avatar if you provide
              them.
            </li>
            <li>
              What you capture: notes and transcripts, audio metadata (and audio when audio clips
              are enabled), meals, vinyl records and images, todos, folders, and tags.
            </li>
            <li>
              Product analytics: an event name, small properties such as IDs or counts, and a
              timestamp. No IP address, user agent, referrer, or free-text content.
            </li>
            <li>Usage counters used to enforce the free-tier limits.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-ink text-[16px] font-semibold">Where it goes</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>Clerk handles sign-in and account identity.</li>
            <li>
              OpenAI processes transcription and AI analysis. Content you submit for those features
              is sent to OpenAI under its API terms.
            </li>
            <li>
              AWS S3 stores audio and images when those features are enabled; SES sends admin
              notifications.
            </li>
            <li>Railway hosts the application and database.</li>
          </ul>
        </section>

        <section>
          <h2 className="text-ink text-[16px] font-semibold">Retention</h2>
          <p className="mt-2">
            Analytics events are deleted after 365 days. Your notes, meals, records, and audio stay
            until you delete them or delete your account. Account deletion removes your content,
            embeddings, shares, analytics, and queued notifications.
          </p>
        </section>

        <section>
          <h2 className="text-ink text-[16px] font-semibold">Your controls</h2>
          <p className="mt-2">
            You can export your notes and data as JSON or Markdown from Settings, and you can delete
            your account from Settings. For anything else, contact{' '}
            <a
              className="text-brand underline underline-offset-2"
              href="mailto:me@andrewriefenstahl.com"
            >
              me@andrewriefenstahl.com
            </a>
            .
          </p>
        </section>
      </div>
    </main>
  )
}
