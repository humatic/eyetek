// The server's saved settings (the machine's, with the active profile's),
// kept current by the event stream (see ServerProvider), so they load again
// when another profile becomes active. Changes save at once and, while
// tracking runs, apply right away (re-applying the settings only restarts
// what changed).

import { useCallback, useState } from "react"
import { toast } from "sonner"

import { api, type Settings } from "@/api/client"
import { useServer } from "@/state/server"

export function useSettings() {
  const { status, settings, setSettings } = useServer()
  const [saving, setSaving] = useState(false)
  const running = status?.pipeline.state === "running" || status?.pipeline.state === "starting"

  const update = useCallback(
    async (patch: Record<string, unknown>) => {
      setSaving(true)
      try {
        const saved: Settings = await api.updateSettings(patch)
        setSettings(saved) // ahead of its event
        if (running) await api.start()
        return saved
      } catch (e) {
        toast.error("Couldn't save the setting", { description: (e as Error).message })
      } finally {
        setSaving(false)
      }
    },
    [running, setSettings],
  )

  return { settings, update, saving }
}
