// Full-window stage for target recording: after a countdown, a circle holds
// still at each target while it shrinks, then glides to the next, and the
// user follows it with their eyes. Nothing is measured: the timing is fixed
// (see targetSequence.ts), and every frame's position is recorded.

import { useEffect, useRef, useState } from "react"

import { DwellTarget, setDiscRadius } from "./DwellTarget"
import { useScreenFilled } from "./fullscreen"
import { getStageOrigin } from "./geometry"
import { CameraReady, FaceHint, FullscreenHelp, Stage, StageTopBar, useStageExit } from "./Stage"
import type { createTargetSequence } from "./targetSequence"

const RADIUS = 56 // target radius, px
const EDGE_GAP = 24 // between a target's edge and the screen's

interface Props {
  sequence: ReturnType<typeof createTargetSequence>
  cameraReady: boolean // the sequence starts once true
  tracking: boolean // false: the camera has lost the face
  wantFullscreen: boolean // the sequence also waits for the screen to be filled
  onFrame: (frame: { coord: [number, number]; origin: [number, number] }) => void
  onDone: () => void
  onCancel: (reason: "cancelled" | "hidden") => void
}

export function SequenceStage({
  sequence,
  cameraReady,
  tracking,
  wantFullscreen,
  onFrame,
  onDone,
  onCancel,
}: Props) {
  const stageRef = useRef<HTMLDivElement>(null)
  const targetRef = useRef<HTMLDivElement>(null)
  const discRef = useRef<HTMLDivElement>(null)
  const [count, setCount] = useState<number | null>(null) // the countdown's seconds
  const [index, setIndex] = useState(-1) // the target shown, once past the countdown
  const filled = useScreenFilled()
  const [skipFullscreen, setSkipFullscreen] = useState(false)
  const playing = cameraReady && (!wantFullscreen || filled || skipFullscreen)

  // Latest callbacks, so the loop never restarts because of them
  const callbacks = useRef({ onFrame, onDone })
  useEffect(() => {
    callbacks.current = { onFrame, onDone }
  })
  useStageExit(onCancel)

  // Play once the camera (and screen) are ready
  useEffect(() => {
    if (!playing) return
    let raf = 0
    let start: number | null = null
    let shownCount: number | null = null
    let shownIndex = -1

    const tick = (now: number) => {
      const stage = stageRef.current
      const el = targetRef.current
      if (!stage || !el) return
      start ??= now
      const frame = sequence.frame((now - start) / 1000)

      // The countdown: no target yet
      const seconds = frame.countdown === null ? null : Math.ceil(frame.countdown)
      if (seconds !== shownCount) {
        shownCount = seconds
        setCount(seconds)
      }
      if (frame.countdown !== null) {
        raf = requestAnimationFrame(tick)
        return
      }

      const pad = RADIUS + EDGE_GAP
      const coord: [number, number] = [
        pad + frame.x * Math.max(0, stage.clientWidth - 2 * pad),
        pad + frame.y * Math.max(0, stage.clientHeight - 2 * pad),
      ]
      el.style.transform = `translate3d(${coord[0]}px, ${coord[1]}px, 0)`
      el.style.visibility = "visible"
      setDiscRadius(discRef.current, RADIUS * frame.size, RADIUS)
      if (frame.index !== shownIndex) {
        shownIndex = frame.index
        setIndex(frame.index)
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
  }, [playing, sequence])

  const total = sequence.targets.length
  return (
    <Stage ref={stageRef} label="Target recording">
      {playing && <DwellTarget ref={targetRef} discRef={discRef} radius={RADIUS} />}
      <StageTopBar onClick={() => onCancel("cancelled")} />
      {playing && count !== null && (
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-4">
          <p className="text-9xl font-semibold tabular-nums" aria-live="assertive">
            {count}
          </p>
          <p className="text-xl text-muted-foreground">Follow the circle with your eyes.</p>
        </div>
      )}
      {playing && index >= 0 && (
        <div className="absolute inset-x-0 bottom-6 flex flex-col items-center gap-2" aria-live="polite">
          <FaceHint tracking={tracking} />
          <p className="text-muted-foreground tabular-nums">
            {index + 1} of {total}
          </p>
        </div>
      )}
      {!playing && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-8">
          <div className="pointer-events-auto flex max-w-xl flex-col items-center gap-6 text-center">
            <p className="text-3xl font-semibold leading-tight">Follow the circle with your eyes.</p>
            <p className="text-lg text-muted-foreground">
              It pauses at {total} spots in turn, then glides to the next. Keep your head as it is.
            </p>
            <CameraReady ready={cameraReady} />
            {cameraReady && <FullscreenHelp onSkip={() => setSkipFullscreen(true)} />}
          </div>
        </div>
      )}
    </Stage>
  )
}
