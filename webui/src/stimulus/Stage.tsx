// Shared pieces of the full-window calibration and test stages: the stage
// itself, its top bar (Cancel/Exit), status lines, and the intro that waits
// for the camera (and the screen to be filled).

import { Check, LoaderCircle, Maximize, X } from "lucide-react"
import { useEffect, useRef, type ReactNode, type Ref } from "react"

import { Button } from "@/components/ui/button"
import {
  fullscreenInstructions,
  fullscreenSupported,
  requestFullscreen,
} from "./fullscreen"

export function Stage({
  ref,
  label,
  children,
}: {
  ref?: Ref<HTMLDivElement>
  label: string
  children: ReactNode
}) {
  return (
    <div
      ref={ref}
      className="dark fixed inset-0 z-50 touch-none select-none overflow-hidden bg-stage text-stage-foreground"
      role="dialog"
      aria-modal="true"
      aria-label={label}
    >
      {children}
    </div>
  )
}

export function StageExitButton({ label = "Cancel", onClick }: { label?: string; onClick: () => void }) {
  return (
    <Button variant="outline" onClick={onClick} className="shrink-0 bg-stage/80">
      <X aria-hidden />
      {label}
    </Button>
  )
}

// Centered at the top: for stages whose targets use the corners
export function StageTopBar({ label, onClick }: { label?: string; onClick: () => void }) {
  return (
    <div className="absolute inset-x-0 top-0 flex justify-center p-4">
      <StageExitButton label={label} onClick={onClick} />
    </div>
  )
}

export function FaceHint({ tracking }: { tracking: boolean }) {
  if (tracking) return null
  return (
    <p className="flex items-center gap-2 rounded-lg bg-card/90 px-4 py-2 text-warning">
      <LoaderCircle className="size-5 animate-spin" aria-hidden />
      Looking for your face…
    </p>
  )
}

export function CameraReady({ ready }: { ready: boolean }) {
  return (
    <p
      className={`flex items-center gap-3 rounded-lg bg-card px-5 py-3 ${ready ? "text-success" : ""}`}
      aria-live="polite"
    >
      {ready ? (
        <Check className="size-6" aria-hidden />
      ) : (
        <LoaderCircle className="size-6 animate-spin" aria-hidden />
      )}
      {ready ? "Camera ready" : "Starting the camera…"}
    </p>
  )
}

// When fullscreen didn't start (or the browser refuses it): try again, how
// to do it by hand, or go on without it
export function FullscreenHelp({ onSkip }: { onSkip: () => void }) {
  return (
    <div className="flex w-full flex-col items-center gap-4 rounded-xl border border-warning/40 bg-warning/10 p-5">
      <p className="flex items-center gap-2 font-medium text-warning">
        <Maximize className="size-5 shrink-0" aria-hidden />
        Calibration works best using the whole screen.
      </p>
      <p className="text-muted-foreground">{fullscreenInstructions()}</p>
      <div className="flex flex-wrap justify-center gap-3">
        {fullscreenSupported() && (
          <Button onClick={() => requestFullscreen()}>
            <Maximize aria-hidden />
            Go fullscreen
          </Button>
        )}
        <Button variant="outline" onClick={onSkip}>
          Continue anyway
        </Button>
      </div>
    </div>
  )
}

// Cancels on Escape, and when the page is hidden (switching away would spoil
// a calibration)
export function useStageExit(onExit: (reason: "cancelled" | "hidden") => void) {
  const latest = useRef(onExit)
  useEffect(() => {
    latest.current = onExit
  })
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && latest.current("cancelled")
    const onVisibility = () => document.hidden && latest.current("hidden")
    window.addEventListener("keydown", onKey)
    document.addEventListener("visibilitychange", onVisibility)
    return () => {
      window.removeEventListener("keydown", onKey)
      document.removeEventListener("visibilitychange", onVisibility)
    }
  }, [])
}
