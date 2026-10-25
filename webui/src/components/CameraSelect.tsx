import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import type { Camera } from "@/api/client"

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
