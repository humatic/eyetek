// Full-window stage for tracking calibration: the user looks at the center of
// each target until it shrinks away and pops; then the next one appears.
// Dwell is measured by the server (from the camera); the stage shrinks each
// target as its dwell grows and moves on when it reaches 1.

import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react"

import { DwellTarget, setDiscRadius } from "./DwellTarget"
import { useScreenFilled } from "./fullscreen"
import { getStageOrigin } from "./geometry"
import {
  CameraReady,
  FaceHint,
  FullscreenHelp,
  Stage,
  StageTopBar,
  useStageExit,
} from "./Stage"

const INTRO_MS = 2000 // shown before the first target, once ready
const POP_MS = 500 // the pop, before the next target
const INNER_RATIO = 0.28 // smallest disc, as a share of the full radius
const SIZE_SMOOTHING_S = 0.12 // eases the ~30 Hz dwell reports
const EDGE_GAP = 24 // between a target's edge and the screen's

// The four corners, clockwise from the top left
export const CORNERS: [number, number][] = [
  [0, 0],
  [1, 0],
  [1, 1],
  [0, 1],
]

export interface DwellReport {
  value: number
  target: number
}

interface Props {
  targets: [number, number][] // normalized positions, in order
  cameraReady: boolean // targets start once true
  tracking: boolean // false: the camera has lost the face
  wantFullscreen: boolean // targets also wait for the screen to be filled
  dwellRef: RefObject<DwellReport | null> // latest report, read every frame
  onTargetShown: (index: number) => void
  onFrame: (frame: { coord: [number, number]; origin: [number, number] }) => void
  onDone: () => void
  onCancel: (reason: "cancelled" | "hidden") => void
  radius?: number
  heading?: string // above the instructions, e.g. which camera's turn it is
}

export function DwellStage({
  targets,
  cameraReady,
  tracking,
  wantFullscreen,
  dwellRef,
  onTargetShown,
  onFrame,
  onDone,
  onCancel,
  radius = 72,
  heading,
}: Props) {
  const stageRef = useRef<HTMLDivElement>(null)
  const targetRef = useRef<HTMLDivElement>(null)
  const discRef = useRef<HTMLDivElement>(null)
  const [phase, setPhase] = useState<"intro" | "target" | "pop" | "done">("intro")
  const [index, setIndex] = useState(0)
  const filled = useScreenFilled()
  const [skipFullscreen, setSkipFullscreen] = useState(false)
  const screenOk = !wantFullscreen || filled || skipFullscreen

  // Latest callbacks, so the loops never restart because of them
  const callbacks = useRef({ onTargetShown, onFrame, onDone })
  useEffect(() => {
    callbacks.current = { onTargetShown, onFrame, onDone }
  })
  useStageExit(onCancel)

  // Target center in page pixels, kept clear of the edges
  const coordOf = (i: number): [number, number] => {
    const stage = stageRef.current!
    const pad = radius + EDGE_GAP
    const [nx, ny] = targets[i]
    return [
      pad + nx * Math.max(0, stage.clientWidth - 2 * pad),
      pad + ny * Math.max(0, stage.clientHeight - 2 * pad),
    ]
  }

  const place = (coord: [number, number]) => {
    const el = targetRef.current
    if (!el) return
    el.style.transform = `translate3d(${coord[0]}px, ${coord[1]}px, 0)`
    el.style.visibility = "visible"
  }

  // Intro, then the first target once the camera (and screen) are ready
  useEffect(() => {
    if (phase !== "intro" || !cameraReady || !screenOk) return
    const timer = setTimeout(() => setPhase("target"), INTRO_MS)
    return () => clearTimeout(timer)
  }, [phase, cameraReady, screenOk])

  // Position each new target before it paints
  useLayoutEffect(() => {
    if (phase === "target" || phase === "pop") place(coordOf(index))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, index])

  // Dwell on the current target
  useEffect(() => {
    if (phase !== "target") return
    callbacks.current.onTargetShown(index)
    let size = 1 // smoothed size, 1 = full
    let last: number | null = null
    let raf = 0

    const tick = (now: number) => {
      if (!stageRef.current) return
      // Only this target's dwell counts (an earlier one's may still arrive)
      const report = dwellRef.current
      const value = report?.target === index ? report.value : 0
      // Ease the size toward the dwell, independent of frame rate
      const dt = last === null ? 0 : (now - last) / 1000
      last = now
      size += (1 - value - size) * (1 - Math.exp(-dt / SIZE_SMOOTHING_S))
      setDiscRadius(discRef.current, radius * (INNER_RATIO + size * (1 - INNER_RATIO)), radius)

      const coord = coordOf(index)
      place(coord)
      callbacks.current.onFrame({ coord, origin: getStageOrigin() })

      if (value >= 1) {
        setPhase("pop")
        return
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, index])

  // The pop, then the next target, or done
  useEffect(() => {
    if (phase !== "pop") return
    const raf = requestAnimationFrame(() => setDiscRadius(discRef.current, 0, radius))
    const timer = setTimeout(() => {
      if (index + 1 < targets.length) {
        setIndex(index + 1)
        setPhase("target")
      } else {
        setPhase("done")
        callbacks.current.onDone()
      }
    }, POP_MS)
    return () => {
      cancelAnimationFrame(raf)
      clearTimeout(timer)
    }
  }, [phase, index, targets.length, radius])

  const showTarget = phase === "target" || phase === "pop"

  return (
    <Stage ref={stageRef} label="Tracking calibration">
      {showTarget && (
        <DwellTarget
          key={index}
          ref={targetRef}
          discRef={discRef}
          radius={radius}
          popping={phase === "pop"}
        />
      )}
      <StageTopBar onClick={() => onCancel("cancelled")} />
      {showTarget && (
        <div
          className="absolute inset-x-0 bottom-6 flex flex-col items-center gap-2"
          aria-live="polite"
        >
          <FaceHint tracking={tracking} />
          <p className="text-muted-foreground tabular-nums">
            {index + 1} of {targets.length}
          </p>
        </div>
      )}
      {phase === "intro" && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-8">
          <div className="pointer-events-auto flex max-w-xl flex-col items-center gap-6 text-center">
            {heading && <p className="text-lg font-medium text-primary">{heading}</p>}
            <p className="text-3xl font-semibold leading-tight">
              Look at the center of each circle until it pops.
            </p>
            <p className="text-lg text-muted-foreground">One circle at a time, in each corner.</p>
            <CameraReady ready={cameraReady} />
            {!screenOk && <FullscreenHelp onSkip={() => setSkipFullscreen(true)} />}
          </div>
        </div>
      )}
    </Stage>
  )
}
