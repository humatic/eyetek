// Gesture test: runs tracking with gestures on (the saved settings otherwise)
// and lights up each gesture as it's recognized, with the model's live
// signal underneath. The previous state is restored on the way out,
// including an app's overrides if it had started tracking.

import { LoaderCircle } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { api, type Settings, type StartPipeline } from "@/api/client"
import { useEvents } from "@/api/events"
import { ErrorAlert } from "@/components/common"
import { SubflowPage } from "@/components/SubflowPage"
import { Card, CardContent } from "@/components/ui/card"
import { gestureLabel } from "@/lib/labels"
import { cn } from "@/lib/utils"
import { handOverPipeline } from "@/state/handover"
import { useServer } from "@/state/server"

// The settings' pipeline, with gestures on
function testConfig(settings: Settings) {
  return {
    tracking: {
      cameras: settings.tracking.cameras,
      mode: settings.tracking.mode,
      smoothing: settings.tracking.smoothing,
    },
    gestures: {
      enabled: true,
      cameras: settings.gestures.cameras,
      gestures: settings.gestures.gestures,
    },
  }
}

export function GestureTestPage() {
  const navigate = useNavigate()
  const { status } = useServer()
  const pipeline = status?.pipeline
  const [active, setActive] = useState<Record<string, boolean>>({})
  const [reportsNone, setReportsNone] = useState(false)
  // Raw signals arrive per frame; the bars show a copy taken a few times a
  // second
  const latest = useRef<Record<string, number>>({})
  const changed = useRef(false)
  const [signals, setSignals] = useState<Record<string, number>>({})

  // Run with gestures on; restore on the way out
  useEffect(() => {
    let previous: StartPipeline | null = null // how to restart what ran
    ;(async () => {
      try {
        const [current, settings] = await Promise.all([api.status(), api.settings()])
        const { state, overrides, client } = current.pipeline
        if (state === "running" || state === "starting") {
          previous = { overrides: overrides ?? null, client: client ?? null }
        }
        setReportsNone(settings.gestures.gestures?.length === 0)
        await api.apply(testConfig(settings))
      } catch (e) {
        toast.error("Couldn't start gestures", { description: (e as Error).message })
        navigate("/gestures")
      }
    })()
    return () => {
      handOverPipeline()
      ;(previous ? api.start(previous) : api.stop()).catch(() => {})
    }
  }, [navigate])

  useEvents(["gesture", "raw_gesture"], (event) => {
    if (event.type === "gesture") setActive((a) => ({ ...a, [event.gesture]: event.state === "ACTIVE" }))
    else if (event.type === "raw_gesture") {
      latest.current[event.gesture] = event.signal
      changed.current = true
    }
  })

  useEffect(() => {
    const timer = setInterval(() => {
      if (changed.current) setSignals({ ...latest.current })
      changed.current = false
    }, 100)
    return () => clearInterval(timer)
  }, [])

  const reported = pipeline?.gesture_model_ids.length
    ? pipeline.gestures.length
      ? pipeline.gestures
      : Object.keys(signals).sort()
    : []

  return (
    <SubflowPage
      backTo="/gestures"
      backLabel="Gestures"
      title="Test gestures"
      description="Make a gesture: its tile lights up while it's recognized."
      wide
    >
      {pipeline?.state === "error" && pipeline.error && <ErrorAlert message={pipeline.error} />}
      {pipeline?.state === "running" && pipeline.gesture_model_ids.length === 0 && (
        <ErrorAlert
          title="No gestures to test"
          message={
            reportsNone
              ? "No gestures are reported. Turn on Report for the ones you want to test."
              : "Record and train a gesture for this camera first."
          }
        />
      )}
      {pipeline?.state !== "running" && pipeline?.state !== "error" && (
        <p className="flex items-center gap-2 text-muted-foreground">
          <LoaderCircle className="size-5 animate-spin" aria-hidden />
          Starting the camera…
        </p>
      )}
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4" aria-live="polite">
        {reported.map((name) => (
          <li key={name}>
            <Card
              className={cn(
                "transition-colors",
                active[name] && "border-primary bg-accent text-accent-foreground",
              )}
            >
              <CardContent className="space-y-3">
                <p className="font-medium">
                  {gestureLabel(name)}
                  <span className="sr-only">{active[name] ? " (active)" : ""}</span>
                </p>
                <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-100"
                    style={{ width: `${Math.round(100 * (signals[name] ?? 0))}%` }}
                  />
                </div>
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>
    </SubflowPage>
  )
}
