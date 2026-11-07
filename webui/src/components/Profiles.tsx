// Profiles: each has its own tracking, gesture and mouse settings, while the rest
// (the screen, the cameras' details, extra cameras, startup) belong to this
// computer. The header shows the active profile and switches it; the System
// page manages them; "All profiles" marks the settings every profile shares.

import { Check, Pencil, Plus, Trash2, UserRound } from "lucide-react"
import { useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { api, type ProfileInfo } from "@/api/client"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useServer } from "@/state/server"

const MANAGE = "__manage" // the switcher's "Manage profiles" entry

// The active profile's id: data that depends on the settings loads again
// when it changes
export function useProfileId() {
  return useServer().status?.profile.id
}

async function activate(profile: ProfileInfo) {
  try {
    await api.activateProfile(profile.id)
  } catch (e) {
    toast.error("Couldn't switch profiles", { description: (e as Error).message })
  }
}

export function ProfileSwitcher() {
  const { status, profiles, reloadProfiles } = useServer()
  const navigate = useNavigate()
  const [pending, setPending] = useState(false)
  const active = status?.profile
  if (!active) return null
  const list = profiles?.some((p) => p.id === active.id) ? profiles : [active]

  const choose = async (value: string) => {
    if (value === MANAGE) {
      navigate("/system")
      return
    }
    const profile = list.find((p) => p.id === value)
    if (!profile || profile.id === active.id) return
    setPending(true)
    await activate(profile)
    setPending(false)
  }

  return (
    <Select value={active.id} onValueChange={choose} onOpenChange={(open) => open && reloadProfiles()}>
      <SelectTrigger aria-label="Profile" size="sm" className="h-9 max-w-44" disabled={pending}>
        <UserRound aria-hidden />
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper" align="end">
        {list.map((p) => (
          <SelectItem key={p.id} value={p.id}>
            {p.name}
          </SelectItem>
        ))}
        <SelectSeparator />
        <SelectItem value={MANAGE}>Manage profiles…</SelectItem>
      </SelectContent>
    </Select>
  )
}

// Marks a setting every profile shares, once there's more than one profile
export function SharedBadge() {
  const { profiles } = useServer()
  if (!profiles || profiles.length < 2) return null
  return (
    <Badge variant="outline" className="font-normal text-muted-foreground" title="Shared by every profile">
      All profiles
    </Badge>
  )
}

export function ProfilesCard() {
  const { status, profiles, reloadProfiles } = useServer()
  const active = status?.profile
  const [name, setName] = useState("")
  const [creating, setCreating] = useState(false)

  const create = async () => {
    setCreating(true)
    try {
      const profile = await api.createProfile(name.trim(), active?.id)
      setName("")
      reloadProfiles()
      await activate(profile)
    } catch (e) {
      toast.error("Couldn't add the profile", { description: (e as Error).message })
    } finally {
      setCreating(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Profiles</CardTitle>
        <CardDescription>
          Each profile has its own tracking, gesture and mouse settings: the camera, mode, steadiness, active
          calibration, gestures, and the mouse's gestures, cursor and clicking. The screen size, the cameras' details,
          extra cameras and startup belong to this computer, and every profile shares them, as it does calibrations and
          gesture recordings.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        <ul className="divide-y">
          {(profiles ?? []).map((profile) => (
            <ProfileRow key={profile.id} profile={profile} onChanged={reloadProfiles} />
          ))}
        </ul>
        <form
          className="flex flex-col gap-3 sm:flex-row"
          onSubmit={(e) => {
            e.preventDefault()
            create()
          }}
        >
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="New profile's name"
            aria-label="New profile's name"
            maxLength={100}
          />
          <Button type="submit" disabled={!name.trim() || creating} className="shrink-0">
            <Plus aria-hidden />
            Add profile
          </Button>
        </form>
        <p className="text-sm text-muted-foreground">
          A new profile starts with the {active?.name ?? "current"} profile's settings, and becomes the active one.
        </p>
      </CardContent>
    </Card>
  )
}

function ProfileRow({ profile, onChanged }: { profile: ProfileInfo; onChanged: () => void }) {
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(profile.name)
  const builtIn = profile.id === "default"

  const rename = async () => {
    try {
      await api.renameProfile(profile.id, name.trim())
      setEditing(false)
      onChanged()
    } catch (e) {
      toast.error("Couldn't rename it", { description: (e as Error).message })
    }
  }

  const remove = async () => {
    try {
      await api.deleteProfile(profile.id)
      onChanged()
    } catch (e) {
      toast.error("Couldn't delete it", { description: (e as Error).message })
    }
  }

  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        {editing ? (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              rename()
            }}
          >
            <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} aria-label="Name" maxLength={100} />
            <Button type="submit" disabled={!name.trim()}>
              Save
            </Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </form>
        ) : (
          <p className="flex flex-wrap items-center gap-2 font-medium">
            {profile.name}
            {profile.active && (
              <Badge className="gap-1">
                <Check className="size-3.5" aria-hidden />
                Active
              </Badge>
            )}
          </p>
        )}
      </div>
      {!editing && (
        <div className="flex gap-2">
          {!profile.active && (
            <Button variant="outline" onClick={() => activate(profile)}>
              Use
            </Button>
          )}
          {!builtIn && (
            <>
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Rename ${profile.name}`}
                onClick={() => {
                  setName(profile.name)
                  setEditing(true)
                }}
              >
                <Pencil aria-hidden />
              </Button>
              <AlertDialog>
                <AlertDialogTrigger asChild>
                  <Button variant="ghost" size="icon" aria-label={`Delete ${profile.name}`}>
                    <Trash2 aria-hidden />
                  </Button>
                </AlertDialogTrigger>
                <AlertDialogContent>
                  <AlertDialogHeader>
                    <AlertDialogTitle>Delete the {profile.name} profile?</AlertDialogTitle>
                    <AlertDialogDescription>
                      Its settings will be deleted. Calibrations and gesture recordings stay, for the other
                      profiles.
                      {profile.active && " The Default profile becomes the active one."}
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  <AlertDialogFooter>
                    <AlertDialogCancel>Keep it</AlertDialogCancel>
                    <AlertDialogAction onClick={remove}>Delete</AlertDialogAction>
                  </AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
            </>
          )}
        </div>
      )}
    </li>
  )
}
