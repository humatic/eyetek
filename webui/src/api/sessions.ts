// Guided sessions (WebSocket /api/v1/sessions/...). For calibrations, the
// server claims the engine and records while this page shows the targets;
// then it trains and activates the new model, or (gestures) keeps the
// recording for training later. A target recording only records, for
// training the base model. Measuring a camera fits its angles of view from
// a chessboard held up to it. See eyetek/api/sessions.py for the protocols.

import { handOverPipeline } from "@/state/handover"

import { socketUrl, type Schemas } from "./client"

export interface TargetMessage {
  timestamp: number
  origin: [number, number]
  coord: [number, number]
  vel: [number, number]
}

export interface FovProgress {
  found: boolean // the chessboard is in view
  steady: boolean // and held still (only steady views count)
  views: number // different views of it so far
  needed: number
}

export interface FovResult {
  fov: { resolution: [number, number]; degrees: [number, number] }
  error: number // the fit's RMS error, in pixels
  views: number // those used, after dropping outliers
}

export interface TrainingProgress {
  step: number
  total: number | null
}

// Whose turn it is, when a calibration calibrates several cameras in turn
export interface CameraTurn {
  index: number
  total: number
  camera: Schemas["CameraModel"]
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
    onCamera?: (turn: CameraTurn) => void
    onProgress?: (progress: FovProgress) => void
    onResult?: (result: FovResult) => void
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
      case "camera":
        callbacks.onCamera?.(data)
        break
      case "saved":
        end(() => callbacks.onSaved?.(data[savedKey]))
        break
      case "recorded":
        end(() => callbacks.onRecorded?.(data.recording))
        break
      case "progress":
        callbacks.onProgress?.(data)
        break
      case "result":
        end(() => callbacks.onResult?.(data))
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

// One tracking calibration of the cameras (default: the tracking cameras),
// each in turn (onCamera): dwell on each target, finish, and the next
// camera's turn; after the last, training a model per camera
export function calibrateTracking(options: {
  cameras?: string[]
  settings: { repeat: number; dwell_preset: string; fullscreen: boolean }
  screen: Record<string, unknown>
  onCamera?: (turn: CameraTurn) => void
  onDwell?: (report: { value: number; target: number }) => void
  onSaved?: (calibrations: Schemas["ModelInfo"][]) => void
} & SessionCallbacks): SessionController & { reset(target: number): void } {
  const { cameras, settings, screen, ...callbacks } = options
  const session = openSession(
    "/sessions/tracking-calibration",
    { cameras, settings, screen },
    callbacks,
    "calibrations",
  )
  return { ...session, reset: (target: number) => session.send({ type: "reset", target }) }
}

// One target recording: the sequence followed on every connected camera (or
// the given ones), then kept as training data (onSaved gets the recording)
export function recordTargets(options: {
  cameras?: string[]
  settings: Record<string, unknown>
  screen: Record<string, unknown>
  onSaved?: (recording: Schemas["RecordingInfo"]) => void
} & SessionCallbacks): SessionController {
  const { cameras, settings, screen, ...callbacks } = options
  return openSession("/sessions/target-recording", { cameras, settings, screen }, callbacks, "recording")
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

// Measuring a camera's angles of view: a chessboard held up to it from
// different angles (onProgress), then the fitted result, to save (onResult)
export function measureCamera(options: {
  camera: string
  onProgress?: (progress: FovProgress) => void
  onResult?: (result: FovResult) => void
} & SessionCallbacks): Pick<SessionController, "cancel"> {
  const { camera, ...callbacks } = options
  return openSession("/sessions/camera-fov", { camera }, callbacks, "")
}
