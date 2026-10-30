// The server's saved settings (the machine's, with the active profile's).
// Changes save at once and, while tracking runs, apply right away
// (re-applying the settings only restarts what changed). They load again
// when another profile becomes active.

import { useCallback, useState } from "react"
import { toast } from "sonner"

import { api, type Settings } from "@/api/client"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"

export function useSettings() {
  const { status } = useServer()
  const { data: settings, setData } = useData(api.settings, [status?.profile.id])
  const [saving, setSaving] = useState(false)
  const running = status?.pipeline.state === "running" || status?.pipeline.state === "starting"

  const update = useCallback(
    async (patch: Record<string, unknown>) => {
      setSaving(true)
      try {
        const saved: Settings = await api.updateSettings(patch)
        setData(saved)
        if (running) await api.start()
        return saved
      } catch (e) {
        toast.error("Couldn't save the setting", { description: (e as Error).message })
      } finally {
        setSaving(false)
      }
    },
    [running, setData],
  )

  return { settings, update, saving }
}
