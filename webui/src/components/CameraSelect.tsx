import type { Camera } from "@/api/client"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"

// Picks any number of cameras (by UID): a switch per connected camera. With
// `atLeastOne`, the last one on can't be switched off.
export function CameraChecklist({
  id,
  cameras,
  selected,
  onChange,
  disabled,
  atLeastOne = false,
}: {
  id: string
  cameras: Camera[] | undefined
  selected: string[] // UIDs
  onChange: (uids: string[]) => void
  disabled?: boolean
  atLeastOne?: boolean
}) {
  if (cameras && cameras.length === 0) {
    return <p className="text-muted-foreground">No cameras found</p>
  }
  return (
    <ul className="space-y-2" aria-labelledby={id}>
      {cameras?.map((camera) => {
        const on = selected.includes(camera.camera_uid)
        const switchId = `${id}-${camera.camera_uid}`
        return (
          <li key={camera.camera_uid} className="flex items-center gap-3">
            <Switch
              id={switchId}
              checked={on}
              disabled={disabled || (atLeastOne && on && selected.length <= 1)}
              onCheckedChange={(checked) =>
                onChange(
                  checked
                    ? [...selected.filter((uid) => uid !== camera.camera_uid), camera.camera_uid]
                    : selected.filter((uid) => uid !== camera.camera_uid),
                )
              }
            />
            <label htmlFor={switchId} className="min-w-0 truncate">
              {camera.name}
            </label>
          </li>
        )
      })}
    </ul>
  )
}

// Picks a camera (by UID); `placeholder` stands for "no choice" if given
export function CameraSelect({
  id,
  cameras,
  value,
  onChange,
  disabled,
}: {
  id?: string
  cameras: Camera[] | undefined
  value: string | undefined
  onChange: (uid: string) => void
  disabled?: boolean
}) {
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled || !cameras?.length}>
      <SelectTrigger id={id} className="w-full">
        <SelectValue placeholder={cameras?.length === 0 ? "No cameras found" : "Choose a camera"} />
      </SelectTrigger>
      <SelectContent>
        {cameras?.map((c) => (
          <SelectItem key={c.camera_uid} value={c.camera_uid}>
            {c.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
