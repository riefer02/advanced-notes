import { AnswerMarkdown } from '../AnswerMarkdown'
import { DetailSection } from '@/components/ui/detail'
import type { CitationSource } from '../../lib/citations'
import type { NormalizedReview } from '../../lib/review'

export function ReviewSections({
  review,
  sources,
  onOpenSource,
}: {
  review: NormalizedReview | null
  sources: CitationSource[]
  onOpenSource: (sourceId: string) => void
}) {
  if (!review) return null
  const sections = [
    { label: 'Themes', items: review.themes },
    { label: 'What changed', items: review.changes },
    { label: 'Open loops', items: review.openLoops },
    { label: 'Worth considering', items: review.suggestions },
  ].filter((section) => section.items.length > 0)

  if (!sections.length) return null

  return (
    <>
      {sections.map((section) => (
        <DetailSection key={section.label} label={section.label}>
          <ul className="text-ink-muted list-disc space-y-1 pl-5 text-13 leading-5">
            {section.items.map((item, index) => (
              <li key={`${section.label}-${index}`}>
                <AnswerMarkdown
                  markdown={item}
                  sources={sources}
                  onOpenSource={onOpenSource}
                  className="text-13 leading-5"
                />
              </li>
            ))}
          </ul>
        </DetailSection>
      ))}
    </>
  )
}
