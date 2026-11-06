// Testing tracking: a bubble follows the cursor; steer it onto each target
// and hold it there until the target pops. Endless; Exit (or Escape) leaves.
// In modes without positions (Body), the joystick's velocity moves the bubble
// instead, from the stage's center.
// Tracking runs with the saved settings (started here if it isn't running,
// and stopped again on the way out).

import { LoaderCircle } from "lucide-react"
import { useEffect, useLayoutEffect, useRef, useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { api } from "@/api/client"
import { useEvents } from "@/api/events"
import { pxPerCm } from "@/lib/screen"
import { handOverPipeline } from "@/state/handover"
import { useServer } from "@/state/server"
import { DwellTarget, setDiscRadius } from "@/stimulus/DwellTarget"
import { getStageOrigin } from "@/stimulus/geometry"
import { FaceHint, Stage, StageTopBar, useStageExit } from "@/stimulus/Stage"

const BUBBLE_RADIUS = 90 // px
const TARGET_RADIUS = 72 // px
const DWELL_S = 0.8 // hover time that pops a target
const DRAIN_RATE = 2 // hover drains this much faster off the target
const INNER_RATIO = 0.28
const POP_MS = 500
const CURSOR_SMOOTHING_S = 0.06 // eases the ~30 Hz positions into motion
const TRACKING_TIMEOUT_MS = 1000 // no positions this long: face lost
const JOYSTICK_SPEED = 0.5 // stage's shorter side per second at velocity 1
const JOYSTICK_STALE_MS = 500 // an older velocity no longer moves the bubble
const EDGE_GAP = 24
const TOP_GAP = 96 // keeps targets below the Exit button
const GRID = 3 // targets go to random spots in a 3x3 grid, shuffled

function buildTargets(): [number, number][] {
  const targets: [number, number][] = []
  for (let r = 0; r < GRID; r++) {
    for (let c = 0; c < GRID; c++) {
      targets.push([(c + Math.random()) / GRID, (r + Math.random()) / GRID])
    }
  }
  for (let i = targets.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[targets[i], targets[j]] = [targets[j], targets[i]]
  }
  return targets
}

export function TrackingTestPage() {
  const navigate = useNavigate()
  const { status, meta } = useServer()
  const running = status?.pipeline.state === "running"
  const failed = status?.pipeline.state === "error"
  const config = status?.pipeline.config?.tracking
  const mode = meta?.track_modes.find((m) => m.id === config?.mode)
  const joystickOnly = !config?.weights && mode?.weights === null

  const stageRef = useRef<HTMLDivElement>(null)
  const bubbleRef = useRef<HTMLDivElement>(null)
  const targetRef = useRef<HTMLDivElement>(null)
  const discRef = useRef<HTMLDivElement>(null)
  const cursorRef = useRef<{ xy: [number, number]; at: number } | null>(null)
  const joystickRef = useRef<{ velocity: [number, number]; at: number } | null>(null)
  const bubbleXyRef = useRef<[number, number] | null>(null) // page pixels
  const pxPerCmRef = useRef<number | null>(null)
  const hoverRef = useRef(0)
  const phaseRef = useRef<"target" | "pop">("target")
  const targetsRef = useRef(buildTargets())
  const startedHere = useRef(false)

  const [density, setDensity] = useState<number | null>(null) // px per cm
  const [tracking, setTracking] = useState(true)
  const [count, setCount] = useState(0)
  const [phase, setPhase] = useState<"target" | "pop">("target")
  const ready = running && density !== null

  // Start tracking if needed, and learn the screen's pixel density (from its
  // size, a setting)
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        const current = await api.status()
        if (current.pipeline.state === "stopped" || current.pipeline.state === "error") {
          await api.start()
          startedHere.current = true
        }
        const density = pxPerCm(await api.settings())
        if (!cancelled) {
          pxPerCmRef.current = density
          setDensity(density)
        }
      } catch (e) {
        toast.error("Couldn't start tracking", { description: (e as Error).message })
        navigate("/tracking")
      }
    })()
    return () => {
      cancelled = true
      if (startedHere.current) {
        handOverPipeline()
        api.stop().catch(() => {})
      }
    }
  }, [navigate])

  useEvents(["position", "joystick"], (event) => {
    const at = performance.now()
    if (event.type === "position") cursorRef.current = { xy: event.mixed_pos, at }
    else if (event.type === "joystick") joystickRef.current = { velocity: event.velocity, at }
  })

  useStageExit(() => navigate(-1))

  // Whether the camera sees a face (positions or joystick updates keep
  // arriving)
  useEffect(() => {
    const timer = setInterval(() => {
      const last = Math.max(cursorRef.current?.at ?? 0, joystickRef.current?.at ?? 0)
      setTracking(performance.now() - last < TRACKING_TIMEOUT_MS)
    }, 250)
    return () => clearInterval(timer)
  }, [])

  const targetCoord = (stage: HTMLDivElement): [number, number] => {
    const [nx, ny] = targetsRef.current[count % targetsRef.current.length]
    const pad = TARGET_RADIUS + EDGE_GAP
    return [
      pad + nx * Math.max(0, stage.clientWidth - 2 * pad),
      TOP_GAP + ny * Math.max(0, stage.clientHeight - TOP_GAP - pad),
    ]
  }

  // Place each new target before it paints
  useLayoutEffect(() => {
    const stage = stageRef.current
    const el = targetRef.current
    if (!ready || !stage || !el) return
    const [x, y] = targetCoord(stage)
    el.style.transform = `translate3d(${x}px, ${y}px, 0)`
    el.style.visibility = "visible"
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, count])

  // One loop for the whole test: the bubble follows the cursor every frame,
  // and the hover dwell runs while a target waits
  useEffect(() => {
    if (!ready) return
    let raf = 0
    let last: number | null = null
    let bubble = bubbleXyRef.current // kept from target to target

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick)
      const dt = last === null ? 0 : (now - last) / 1000
      last = now
      const stage = stageRef.current
      if (!stage) return
      const W = stage.clientWidth
      const H = stage.clientHeight

      // Cursor (cm from the screen's corner) to page pixels
      const cursor = cursorRef.current
      const ppcm = pxPerCmRef.current
      let onScreen = false
      if (joystickOnly) {
        // The joystick moves the bubble at its velocity, within the stage
        bubble ??= [W / 2, H / 2]
        const joystick = joystickRef.current
        if (joystick && now - joystick.at < JOYSTICK_STALE_MS) {
          const step = JOYSTICK_SPEED * Math.min(W, H) * dt
          bubble = [
            Math.min(Math.max(bubble[0] + joystick.velocity[0] * step, 0), W),
            Math.min(Math.max(bubble[1] + joystick.velocity[1] * step, 0), H),
          ]
        }
        onScreen = true
      } else if (cursor && ppcm) {
        const [ox, oy] = getStageOrigin()
        const raw: [number, number] = [cursor.xy[0] * ppcm - ox, cursor.xy[1] * ppcm - oy]
        const margin = Math.max(W, H) / 2
        onScreen = raw[0] > -margin && raw[0] < W + margin && raw[1] > -margin && raw[1] < H + margin
        const clamped: [number, number] = [
          Math.min(Math.max(raw[0], 0), W),
          Math.min(Math.max(raw[1], 0), H),
        ]
        bubble ??= clamped
        const k = 1 - Math.exp(-dt / CURSOR_SMOOTHING_S)
        bubble = [bubble[0] + (clamped[0] - bubble[0]) * k, bubble[1] + (clamped[1] - bubble[1]) * k]
      }

      bubbleXyRef.current = bubble
      const el = bubbleRef.current
      if (el && bubble) {
        el.style.transform = `translate3d(${bubble[0] - BUBBLE_RADIUS}px, ${bubble[1] - BUBBLE_RADIUS}px, 0)`
        el.style.visibility = "visible"
        el.style.opacity = onScreen ? "1" : "0.35"
      }

      if (phaseRef.current !== "target") return
      const [tx, ty] = targetCoord(stage)
      const inside =
        onScreen && bubble !== null && Math.hypot(bubble[0] - tx, bubble[1] - ty) <= BUBBLE_RADIUS
      const hover = inside
        ? Math.min(DWELL_S, hoverRef.current + dt)
        : Math.max(0, hoverRef.current - DRAIN_RATE * dt)
      hoverRef.current = hover
      const s = 1 - hover / DWELL_S
      setDiscRadius(discRef.current, TARGET_RADIUS * (INNER_RATIO + s * (1 - INNER_RATIO)), TARGET_RADIUS)
      if (hover >= DWELL_S) {
        phaseRef.current = "pop"
        setPhase("pop")
      }
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, count, joystickOnly])

  // The pop, then a new target
  useEffect(() => {
    if (phase !== "pop") return
    const raf = requestAnimationFrame(() => setDiscRadius(discRef.current, 0, TARGET_RADIUS))
    const timer = setTimeout(() => {
      if ((count + 1) % targetsRef.current.length === 0) targetsRef.current = buildTargets()
      hoverRef.current = 0
      phaseRef.current = "target"
      setCount(count + 1)
      setPhase("target")
    }, POP_MS)
    return () => {
      cancelAnimationFrame(raf)
      clearTimeout(timer)
    }
  }, [phase, count])

  return (
    <Stage ref={stageRef} label="Tracking test">
      {ready && (
        <DwellTarget
          key={count}
          ref={targetRef}
          discRef={discRef}
          radius={TARGET_RADIUS}
          popping={phase === "pop"}
        />
      )}
      <div
        ref={bubbleRef}
        className="pointer-events-none absolute left-0 top-0 rounded-full border-2 border-primary/70 bg-primary/15 transition-opacity duration-200"
        style={{ width: 2 * BUBBLE_RADIUS, height: 2 * BUBBLE_RADIUS, visibility: "hidden" }}
        aria-hidden
      />
      <StageTopBar label="Exit" onClick={() => navigate(-1)} />
      <div className="absolute inset-x-0 bottom-6 flex flex-col items-center gap-2 px-4 text-center" aria-live="polite">
        {ready ? (
          <>
            <FaceHint tracking={tracking} />
            <p className="text-muted-foreground">
              {joystickOnly
                ? "Body mode: lean to move the circle onto each target, and hold it there. It doesn't use the calibration."
                : "Steer the circle onto each target and hold it there."}{" "}
              {count > 0 && `${count} done.`}
            </p>
          </>
        ) : failed ? (
          <p className="text-destructive">{status?.pipeline.error}</p>
        ) : (
          <p className="flex items-center gap-2">
            <LoaderCircle className="size-5 animate-spin" aria-hidden />
            Starting tracking…
          </p>
        )}
      </div>
    </Stage>
  )
}
