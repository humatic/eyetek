// Guided calibration sessions (WebSocket /api/v1/sessions/...). The server
// claims the engine and records while this page shows the targets; then it
// trains and activates the new model, or (gestures) keeps the recording for
// training later. See eyetek/api/sessions.py for the protocol.

import { handOverPipeline } from "@/state/handover"

import { socketUrl, type Schemas } from "./client"

export interface TargetMessage {
  timestamp: number
  origin: [number, number]
  coord: [number, number]
  vel: [number, number]
}

export interface TrainingProgress {
  step: number
  total: number | null
}

interface SessionCallbacks {
  onState?: (state: "acquiring" | "ready") => void
  onTracking?: (tracking: boolean) => void
  onTraining?: (progress: TrainingProgress) => void
  onError?: (detail: string) => void
}

export interface SessionController {
  sendTarget(target: TargetMessage): void
  finish(options?: { train?: boolean }): void
  cancel(): void
}

function openSession<Saved>(
  path: string,
  start: Record<string, unknown>,
  callbacks: SessionCallbacks & {
    onDwell?: (report: { value: number; target: number }) => void
    onSaved?: (saved: Saved) => void
    onRecorded?: (recording: Schemas["GestureRecording"]) => void
  },
  savedKey: string,
) {
  const ws = new WebSocket(socketUrl(path))
  let ended = false
  // However it ends, the server then hands the pipeline back
  const end = (then: () => void) => {
    if (ended) return
    ended = true
    handOverPipeline()
    then()
  }
  const send = (message: object) => {
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(message))
  }

  ws.onopen = () => send({ type: "start", ...start })
  ws.onmessage = (message) => {
    const data = JSON.parse(message.data)
    switch (data.type) {
      case "state":
        callbacks.onState?.(data.state)
        break
      case "dwell":
        callbacks.onDwell?.(data)
        break
      case "tracking":
        callbacks.onTracking?.(data.tracking)
        break
      case "training":
        callbacks.onTraining?.({ step: data.step, total: data.total })
        break
      case "saved":
        end(() => callbacks.onSaved?.(data[savedKey]))
        break
      case "recorded":
        end(() => callbacks.onRecorded?.(data.recording))
        break
      case "error":
        end(() => callbacks.onError?.(data.detail))
        break
    }
  }
  ws.onclose = () => end(() => callbacks.onError?.("Lost the connection to Eyetek"))

  return {
    send,
    sendTarget: (target: TargetMessage) => send({ type: "target", ...target }),
    finish: (options?: { train?: boolean }) => send({ type: "finish", ...options }),
    cancel: () => {
      if (!ended) handOverPipeline()
      ended = true // a cancel isn't an error
      send({ type: "cancel" })
      ws.close()
    },
  }
}

// One tracking calibration: dwell on each target in turn, then training
export function calibrateTracking(options: {
  camera?: string | null
  settings: { repeat: number; dwell_preset: string; fullscreen: boolean }
  screen: Record<string, unknown>
  onDwell?: (report: { value: number; target: number }) => void
  onSaved?: (calibration: Schemas["ModelInfo"]) => void
} & SessionCallbacks): SessionController & { reset(target: number): void } {
  const { camera, settings, screen, ...callbacks } = options
  const session = openSession(
    "/sessions/tracking-calibration",
    { camera: camera ?? undefined, settings, screen },
    callbacks,
    "calibration",
  )
  return { ...session, reset: (target: number) => session.send({ type: "reset", target }) }
}

// One gesture calibration: the gesture done in time with the sweeps, then
// retraining the camera's gesture model (onSaved), or, finishing with
// train: false, keeping the recording to train later (onRecorded)
export function calibrateGesture(options: {
  camera?: string | null
  gesture: string
  settings: Record<string, unknown>
  screen: Record<string, unknown>
  onSaved?: (model: Schemas["ModelInfo"]) => void
  onRecorded?: (recording: Schemas["GestureRecording"]) => void
} & SessionCallbacks): SessionController {
  const { camera, gesture, settings, screen, ...callbacks } = options
  return openSession(
    "/sessions/gesture-calibration",
    { camera: camera ?? undefined, gesture, settings, screen },
    callbacks,
    "model",
  )
}
