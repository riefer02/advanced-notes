import { useEffect, useRef, useState } from 'react'
import { ListChecks, Mic, Monitor, Moon, Palette, Sun, X } from 'lucide-react'

import { useTheme, type Theme } from '../theme/ThemeProvider'
import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader } from '@/components/ui/detail'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useUserSettings, useUpdateUserSettings } from '../../hooks/useSettings'
import { SettingRow } from './SettingRow'

const THEME_OPTIONS: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
  { value: 'system', label: 'System', icon: Monitor },
]

/** Common spoken languages, stored as ISO 639-1 codes for the transcriber. */
const LANGUAGE_OPTIONS: { code: string; name: string }[] = [
  { code: 'en', name: 'English' },
  { code: 'es', name: 'Spanish' },
  { code: 'fr', name: 'French' },
  { code: 'de', name: 'German' },
  { code: 'it', name: 'Italian' },
  { code: 'pt', name: 'Portuguese' },
  { code: 'nl', name: 'Dutch' },
  { code: 'sv', name: 'Swedish' },
  { code: 'no', name: 'Norwegian' },
  { code: 'da', name: 'Danish' },
  { code: 'fi', name: 'Finnish' },
  { code: 'pl', name: 'Polish' },
  { code: 'tr', name: 'Turkish' },
  { code: 'ru', name: 'Russian' },
  { code: 'uk', name: 'Ukrainian' },
  { code: 'ar', name: 'Arabic' },
  { code: 'he', name: 'Hebrew' },
  { code: 'hi', name: 'Hindi' },
  { code: 'bn', name: 'Bengali' },
  { code: 'ta', name: 'Tamil' },
  { code: 'th', name: 'Thai' },
  { code: 'vi', name: 'Vietnamese' },
  { code: 'id', name: 'Indonesian' },
  { code: 'ja', name: 'Japanese' },
  { code: 'ko', name: 'Korean' },
  { code: 'zh', name: 'Chinese' },
]

const MAX_LANGUAGES = 5

function languageName(code: string): string {
  return LANGUAGE_OPTIONS.find((option) => option.code === code)?.name ?? code.toUpperCase()
}

export function PreferencesSettings() {
  return (
    <div className="space-y-4">
      <AppearanceCard />
      <TranscriptionCard />
      <TodoExtractionCard />
    </div>
  )
}

function AppearanceCard() {
  const { theme, setTheme } = useTheme()

  return (
    <DetailCard>
      <DetailCardHeader
        icon={Palette}
        title="Appearance"
        subtitle="Pick a theme, or follow your device."
      />
      <div className="border-line border-t px-4 py-4">
        <div role="group" aria-label="Theme">
          <div className="bg-surface-muted grid grid-cols-3 gap-1 rounded-lg p-1">
            {THEME_OPTIONS.map(({ value, label, icon: Icon }) => {
              const active = theme === value
              return (
                <button
                  key={value}
                  type="button"
                  onClick={() => setTheme(value)}
                  aria-pressed={active}
                  className={`focus-visible:ring-ring flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-medium transition-all focus-visible:ring-2 focus-visible:outline-none ${
                    active
                      ? 'bg-surface-raised text-ink shadow-card'
                      : 'text-ink-subtle hover:text-ink'
                  }`}
                >
                  <Icon className="size-3.5" />
                  {label}
                </button>
              )
            })}
          </div>
        </div>
      </div>
    </DetailCard>
  )
}

function TranscriptionCard() {
  const { data: settings, isLoading, isError } = useUserSettings()
  const updateLanguages = useUpdateUserSettings()
  const [languages, setLanguages] = useState<string[]>([])
  const initializedRef = useRef(false)

  useEffect(() => {
    if (settings && !initializedRef.current) {
      setLanguages(settings.transcription_languages ?? [])
      initializedRef.current = true
    }
  }, [settings])

  const savedLanguages = settings?.transcription_languages ?? []
  const hasChanges =
    languages.length !== savedLanguages.length ||
    languages.some((code) => !savedLanguages.includes(code))

  const handleAdd = (code: string) => {
    setLanguages((current) =>
      current.includes(code) || current.length >= MAX_LANGUAGES ? current : [...current, code]
    )
  }

  const handleRemove = (code: string) => {
    setLanguages((current) => current.filter((language) => language !== code))
  }

  return (
    <DetailCard>
      <DetailCardHeader
        icon={Mic}
        title="Transcription"
        subtitle="Hint at the languages you speak so names transcribe accurately."
      />
      <div className="border-line space-y-3 border-t px-4 py-4">
        {isLoading ? (
          <div className="text-ink-subtle text-[13px]">Loading settings…</div>
        ) : isError ? (
          <p className="text-destructive text-[13px]">
            Could not load settings. Refresh the page to try again.
          </p>
        ) : settings ? (
          <>
            <div className="space-y-2">
              <Label htmlFor="add-language">Preferred languages</Label>
              {languages.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {languages.map((code) => (
                    <span
                      key={code}
                      className="border-line bg-surface-muted text-ink inline-flex items-center gap-1 rounded-full border py-0.5 pr-1 pl-2.5 text-xs"
                    >
                      {languageName(code)}
                      <button
                        type="button"
                        onClick={() => handleRemove(code)}
                        aria-label={`Remove ${languageName(code)}`}
                        className="text-ink-subtle hover:text-ink hover:bg-surface-sunken focus-visible:ring-ring rounded-full p-0.5 transition-colors focus-visible:ring-2 focus-visible:outline-none"
                      >
                        <X className="size-3" aria-hidden />
                      </button>
                    </span>
                  ))}
                </div>
              ) : (
                <p className="text-ink-subtle text-xs">Autodetect (default)</p>
              )}
              <Select
                value=""
                onValueChange={handleAdd}
                disabled={languages.length >= MAX_LANGUAGES}
              >
                <SelectTrigger id="add-language" className="w-full sm:w-56">
                  <SelectValue
                    placeholder={
                      languages.length >= MAX_LANGUAGES
                        ? 'Maximum of 5 languages'
                        : 'Add a language'
                    }
                  />
                </SelectTrigger>
                <SelectContent>
                  {LANGUAGE_OPTIONS.filter((option) => !languages.includes(option.code)).map(
                    (option) => (
                      <SelectItem key={option.code} value={option.code}>
                        {option.name}
                      </SelectItem>
                    )
                  )}
                </SelectContent>
              </Select>
              <p className="text-ink-subtle text-xs leading-4">
                Up to 5. Leave empty to detect the language automatically.
              </p>
            </div>
            <div className="flex items-center justify-between gap-3">
              <div className="text-xs">
                {updateLanguages.isError && (
                  <p className="text-destructive">
                    {updateLanguages.error?.message || 'Could not save.'}
                  </p>
                )}
                {updateLanguages.isSuccess && !hasChanges && (
                  <p className="text-positive">Saved.</p>
                )}
              </div>
              <Button
                size="sm"
                onClick={() => updateLanguages.mutate({ transcription_languages: languages })}
                loading={updateLanguages.isPending}
                disabled={!hasChanges}
              >
                Save languages
              </Button>
            </div>
          </>
        ) : null}
      </div>
    </DetailCard>
  )
}

function TodoExtractionCard() {
  const { data: settings, isLoading, isError } = useUserSettings()
  const updateAutoAccept = useUpdateUserSettings()

  return (
    <DetailCard>
      <DetailCardHeader
        icon={ListChecks}
        title="Todo extraction"
        subtitle="Control what happens to tasks found in your notes."
      />
      <div className="border-line border-t px-4 py-4">
        {isLoading ? (
          <div className="text-ink-subtle text-[13px]">Loading settings…</div>
        ) : isError ? (
          <p className="text-destructive text-[13px]">
            Could not load settings. Refresh the page to try again.
          </p>
        ) : (
          <>
            <SettingRow
              id="auto-accept-todos"
              title="Auto-accept extracted todos"
              description="Add extracted todos to your list immediately. When off, they appear as suggestions to review."
              checked={settings?.auto_accept_todos ?? false}
              onCheckedChange={(checked) => updateAutoAccept.mutate({ auto_accept_todos: checked })}
              disabled={updateAutoAccept.isPending}
            />
            {updateAutoAccept.isError && (
              <p className="text-destructive mt-2 text-xs">
                {updateAutoAccept.error?.message || 'Could not save that change.'}
              </p>
            )}
          </>
        )}
      </div>
    </DetailCard>
  )
}
