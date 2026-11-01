// The body joystick, live: how far the user leans from rest (a dot) against
// the dead zone (a circle), in screen axes, as the cursor would be pushed.

import { useEffect, useState } from "react"

import { useEvents } from "@/api/events"

const STALE_MS = 1000
const SIZE = 120 // px

export function JoystickView({ deadzone }: { deadzone: number }) {
  const [lean, setLean] = useState<{ angle: [number, number]; active: boolean; at: number } | null>(null)
  const [now, setNow] = useState(() => Date.now())

  useEvents(["joystick"], (event) => {
    if (event.type === "joystick") setLean({ angle: event.angle, active: event.active, at: Date.now() })
  })

  // Re-render now and then, so that the view notices when updates stop
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(timer)
  }, [])

  const live = lean && now - lean.at < STALE_MS
  // Degrees from the center to the edge: room for leans well past the dead zone
  const range = Math.max(8, deadzone * 2)
  const r = SIZE / 2
  const scale = (r - 6) / range
  const clamp = (v: number) => Math.min(Math.max(v, -range), range)

  return (
    <div className="flex items-center gap-4">
      <svg
        width={SIZE}
        height={SIZE}
        viewBox={`${-r} ${-r} ${SIZE} ${SIZE}`}
        role="img"
        aria-label={
          live
            ? `Leaning ${Math.hypot(...lean.angle).toFixed(1)} degrees, ${lean.active ? "beyond" : "within"} the dead zone`
            : "No lean measured"
        }
        className="shrink-0 rounded-md border bg-muted/40"
      >
        <line x1={-r} x2={r} y1={0} y2={0} className="stroke-border" />
        <line x1={0} x2={0} y1={-r} y2={r} className="stroke-border" />
        <circle r={deadzone * scale} className="fill-muted stroke-muted-foreground" strokeDasharray="3 3" />
        {live && (
          <circle
            cx={clamp(lean.angle[0]) * scale}
            cy={clamp(lean.angle[1]) * scale}
            r={5}
            className={lean.active ? "fill-primary" : "fill-muted-foreground"}
          />
        )}
      </svg>
      <p className="text-sm text-muted-foreground">
        {live
          ? `${Math.hypot(...lean.angle).toFixed(1)}° from rest${lean.active ? ", moving the cursor" : ""}`
          : "Shows your lean while tracking runs."}
      </p>
    </div>
  )
}
