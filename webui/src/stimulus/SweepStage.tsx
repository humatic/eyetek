// Full-window stage for gesture calibration: a target sweeps out and back
// (see gestureSweep.ts) while the user performs the gesture in time with it.

import { useEffect, useRef, useState } from "react"

import type { createGestureSweep } from "./gestureSweep"
import { getStageOrigin } from "./geometry"
import { CameraReady, FaceHint, Stage, StageTopBar, useStageExit } from "./Stage"

const RADIUS = 56 // target radius, px
const EDGE_GAP = 24

interface Props {
  sweep: ReturnType<typeof createGestureSweep>
  action: string // what to do as the target moves out
  cameraReady: boolean
  tracking: boolean
  onFrame: (frame: { coord: [number, number]; origin: [number, number] }) => void
  onDone: () => void
  onCancel: (reason: "cancelled" | "hidden") => void
}

export function SweepStage({ sweep, action, cameraReady, tracking, onFrame, onDone, onCancel }: Props) {
  const stageRef = useRef<HTMLDivElement>(null)
  const targetRef = useRef<HTMLDivElement>(null)
  const labelRef = useRef<HTMLSpanElement>(null)
  const [repetition, setRepetition] = useState(0)

  const callbacks = useRef({ onFrame, onDone })
  useEffect(() => {
    callbacks.current = { onFrame, onDone }
  })
  useStageExit(onCancel)

  // Animate once the camera is ready
  useEffect(() => {
    if (!cameraReady) return
    let raf = 0
    let start: number | null = null
    let shownRepetition = -1

    const tick = (now: number) => {
      const stage = stageRef.current
      const el = targetRef.current
      if (!stage || !el) return
      start ??= now
      const frame = sweep.frame((now - start) / 1000)
      const pad = RADIUS + EDGE_GAP
      const coord: [number, number] = [
        pad + frame.x * Math.max(0, stage.clientWidth - 2 * pad),
        pad + frame.y * Math.max(0, stage.clientHeight - 2 * pad),
      ]
      el.style.transform = `translate3d(${coord[0] - RADIUS}px, ${coord[1] - RADIUS}px, 0)`
      el.style.visibility = "visible"
      if (labelRef.current) labelRef.current.textContent = frame.label
      if (frame.repetition !== shownRepetition) {
        shownRepetition = frame.repetition
        setRepetition(frame.repetition)
      }
      callbacks.current.onFrame({ coord, origin: getStageOrigin() })
      if (frame.done) {
        callbacks.current.onDone()
        return
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [cameraReady, sweep])

  return (
    <Stage ref={stageRef} label="Gesture calibration">
      <div
        ref={targetRef}
        className="pointer-events-none absolute left-0 top-0 flex items-center justify-center rounded-full bg-target text-3xl font-semibold text-stage shadow-[0_0_40px_6px] shadow-target/30"
        style={{ width: 2 * RADIUS, height: 2 * RADIUS, visibility: "hidden" }}
        aria-hidden
      >
        <span ref={labelRef} className="tabular-nums" />
      </div>
      <StageTopBar onClick={() => onCancel("cancelled")} />
      <div
        className="absolute inset-x-0 bottom-6 flex flex-col items-center gap-2 px-4 text-center"
        aria-live="polite"
      >
        {cameraReady ? (
          <>
            <FaceHint tracking={tracking} />
            <p className="text-xl font-medium">{action} as the circle moves out.</p>
            <p className="text-muted-foreground tabular-nums">
              {repetition === 0 ? "Get ready" : `${repetition} of ${sweep.repeat}`}
            </p>
          </>
        ) : (
          <CameraReady ready={false} />
        )}
      </div>
    </Stage>
  )
}
