// When an app started the pipeline with settings of its own (overrides), the
// saved settings still show and save as usual, but what they override
// doesn't take effect until the app's run ends. A banner says who is running
// it and what it changes, and badges mark the settings it overrides.

import { Info } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { api } from "@/api/client"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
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
import { clientName, describeOverrides, isOverridden } from "@/lib/overrides"
import { useServer } from "@/state/server"

// The running pipeline's overrides and client (none while it's stopped)
export function useOverrides() {
  const { status } = useServer()
  const pipeline = status?.pipeline
  const running = !!pipeline && pipeline.state !== "stopped"
  return {
    overrides: running ? pipeline.overrides : null,
    client: running ? pipeline.client : null,
  }
}

function joinWords(words: string[]) {
  if (words.length <= 1) return words.join("")
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`
}

export function OverridesBanner() {
  const { overrides, client } = useOverrides()
  const [pending, setPending] = useState(false)
  if (!overrides && !client) return null

  const who = clientName(client)
  const changes = describeOverrides(overrides)

  const useSaved = async () => {
    setPending(true)
    try {
      await api.start({ overrides: null, client: null })
    } catch (e) {
      toast.error("Couldn't switch to your settings", { description: (e as Error).message })
    } finally {
      setPending(false)
    }
  }

  return (
    <Alert>
      <Info aria-hidden />
      <AlertTitle>{client ? `Tracking runs for ${who}` : "Tracking runs with changed settings"}</AlertTitle>
      <AlertDescription className="gap-3">
        {changes.length > 0 ? (
          <>
            <p>
              While it runs, it changes {joinWords(changes)}. Your saved settings stay as they are, and apply
              again when it stops.
            </p>
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button variant="outline" disabled={pending}>
                  Use my settings
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>Use your saved settings?</AlertDialogTitle>
                  <AlertDialogDescription>
                    Tracking keeps running, with your saved settings instead of {who}'s. {who} may not work as
                    expected until it starts tracking again.
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Keep them</AlertDialogCancel>
                  <AlertDialogAction onClick={useSaved}>Use my settings</AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </>
        ) : (
          <p>It uses your saved settings.</p>
        )}
      </AlertDescription>
    </Alert>
  )
}

// Marks a setting the running pipeline's overrides change, by its path in
// the settings (e.g. ["tracking", "mode"])
export function OverriddenBadge({ path }: { path: string[] }) {
  const { overrides, client } = useOverrides()
  if (!isOverridden(overrides, path)) return null
  return (
    <Badge variant="outline" className="border-warning/60 bg-warning/10 font-normal text-foreground">
      Overridden by {clientName(client)}
    </Badge>
  )
}
