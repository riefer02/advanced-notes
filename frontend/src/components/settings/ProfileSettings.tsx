import { useEffect, useRef, useState } from 'react'
import { UserRound } from 'lucide-react'

import AvatarUploader from '../AvatarUploader'
import UsernameInput from '../UsernameInput'
import { Button } from '@/components/ui/button'
import { DetailCard, DetailCardHeader } from '@/components/ui/detail'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useMyProfile, useUpdateProfile } from '../../hooks/useProfile'
import { SettingRow } from './SettingRow'

export function ProfileSettings() {
  const { data: profile, isLoading, isError } = useMyProfile()
  const updateProfile = useUpdateProfile()
  const updateDiscoverable = useUpdateProfile()

  const [displayName, setDisplayName] = useState('')
  const [username, setUsername] = useState('')
  const [bio, setBio] = useState('')
  const [hasChanges, setHasChanges] = useState(false)
  const initializedRef = useRef(false)

  // Sync form state from profile data (only on first load).
  useEffect(() => {
    if (profile && !initializedRef.current) {
      setDisplayName(profile.display_name)
      setUsername(profile.username ?? '')
      setBio(profile.bio ?? '')
      initializedRef.current = true
    }
  }, [profile])

  // Track changes — reset stale success message when the user starts editing again.
  useEffect(() => {
    if (!profile) return
    const changed =
      displayName !== profile.display_name ||
      username !== (profile.username ?? '') ||
      bio !== (profile.bio ?? '')
    setHasChanges(changed)
    if (changed) {
      updateProfile.reset()
      updateDiscoverable.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [displayName, username, bio, profile])

  const handleDiscard = () => {
    if (!profile) return
    setDisplayName(profile.display_name)
    setUsername(profile.username ?? '')
    setBio(profile.bio ?? '')
    updateProfile.reset()
  }

  const handleSave = () => {
    const data: {
      display_name?: string
      username?: string | null
      bio?: string
    } = {}

    if (displayName !== profile?.display_name) data.display_name = displayName
    if (username !== (profile?.username ?? '')) {
      data.username = username || null
    }
    if (bio !== (profile?.bio ?? '')) data.bio = bio

    updateProfile.mutate(data)
  }

  return (
    <DetailCard>
      <DetailCardHeader
        icon={UserRound}
        title="Profile"
        subtitle="This is how you appear to friends."
      />
      <div className="border-line space-y-4 border-t px-4 py-4">
        {isLoading ? (
          <div className="text-ink-subtle text-[13px]">Loading profile…</div>
        ) : isError ? (
          <p className="text-destructive text-[13px]">
            Could not load your profile. Refresh the page to try again.
          </p>
        ) : profile ? (
          <>
            <AvatarUploader avatarUrl={profile.avatar_url} displayName={profile.display_name} />

            <div className="space-y-1.5">
              <Label htmlFor="display-name">Display name</Label>
              <Input
                id="display-name"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                maxLength={255}
              />
            </div>

            <UsernameInput
              value={username}
              onChange={setUsername}
              currentUsername={profile.username}
            />

            <div className="space-y-1.5">
              <Label htmlFor="bio">Bio</Label>
              <Textarea
                id="bio"
                value={bio}
                onChange={(e) => setBio(e.target.value)}
                maxLength={1000}
                rows={3}
                placeholder="Tell us about yourself…"
                className="resize-none"
              />
            </div>

            <div>
              <SettingRow
                id="discoverable-toggle"
                title="Discoverable"
                description="Let other people find you by name, username, or email."
                checked={profile.discoverable}
                onCheckedChange={(checked) => updateDiscoverable.mutate({ discoverable: checked })}
                disabled={updateDiscoverable.isPending}
              />
              {updateDiscoverable.isError && (
                <p className="text-destructive mt-2 text-xs">
                  {updateDiscoverable.error?.message || 'Could not save that change.'}
                </p>
              )}
            </div>

            {updateProfile.isError && (
              <p className="text-destructive text-[13px]">{updateProfile.error.message}</p>
            )}
            {updateProfile.isSuccess && !hasChanges && (
              <p className="text-positive text-[13px]">Profile updated.</p>
            )}

            {hasChanges && (
              <div className="border-line flex items-center justify-end gap-3 border-t pt-4">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={handleDiscard}
                  disabled={updateProfile.isPending}
                >
                  Discard
                </Button>
                <Button size="sm" onClick={handleSave} loading={updateProfile.isPending}>
                  Save changes
                </Button>
              </div>
            )}
          </>
        ) : null}
      </div>
    </DetailCard>
  )
}
