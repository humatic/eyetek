// Typed access to Eyetek's HTTP API (/api/v1), from the types generated from
// api/openapi.json (src/api/schema.d.ts; regenerate with `just codegen`).
//
// The UI is served by the server itself, so requests go to the same origin.
// When the server requires a token, opening the UI with ?token=... once sets
// a cookie that every later request (and WebSocket) carries.

import createClient from "openapi-fetch"

import type { components, paths } from "./schema"

export type Schemas = components["schemas"]
export type EngineStatus = Schemas["EngineStatus"]
export type PipelineStatus = Schemas["PipelineStatus"]
export type PipelineConfig = Schemas["PipelineConfig"]
export type StartPipeline = Schemas["StartPipeline"]
export type Settings = Schemas["Settings"]
export type Camera = Schemas["CameraModel"]
export type ModelInfo = Schemas["ModelInfo"]
export type JobInfo = Schemas["JobInfo"]
export type CameraGestures = Schemas["CameraGestures"]
export type GestureRecording = Schemas["GestureRecording"]
export type RecordingInfo = Schemas["RecordingInfo"]
export type Meta = Schemas["Meta"]
export type GestureMeta = Schemas["GestureMeta"]
export type Info = Schemas["Info"]
export type ProfileInfo = Schemas["ProfileInfo"]
export type PositionEvent = Schemas["PositionEvent"]
export type GestureEvent = Schemas["GestureEvent"]
export type RawGestureEvent = Schemas["RawGestureEvent"]
export type ModelKind = "tracking" | "gesture"

export const client = createClient<paths>({ baseUrl: "" })

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

// The server's error detail: a string, or validation errors (422)
function describe(error: unknown): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail
  if (typeof detail === "string") return detail
  if (Array.isArray(detail)) {
    return detail.map((d) => (d as { msg?: string }).msg ?? String(d)).join("; ")
  }
  return "Request failed"
}

// Unwraps an openapi-fetch result: the data (typed as the schema says, T),
// or an ApiError. T is given explicitly because openapi-fetch's inferred
// data types turn tuples (e.g. weights) into plain arrays.
export async function unwrap<T>(
  request: Promise<{ data?: unknown; error?: unknown; response: Response }>,
): Promise<T> {
  let result
  try {
    result = await request
  } catch {
    throw new ApiError("Can't reach the Eyetek server", 0)
  }
  const { data, error, response } = result
  if (error !== undefined || !response.ok) {
    throw new ApiError(describe(error), response.status)
  }
  return data as T
}

// The calls the UI makes, by name
export const api = {
  status: () => unwrap<EngineStatus>(client.GET("/api/v1/status")),
  info: () => unwrap<Info>(client.GET("/api/v1/info")),
  meta: () => unwrap<Meta>(client.GET("/api/v1/meta")),
  cameras: () => unwrap<Camera[]>(client.GET("/api/v1/cameras")),

  apply: (config: PipelineConfig) => unwrap<EngineStatus>(client.PUT("/api/v1/pipeline", { body: config })),
  // Without options, keeps the running pipeline's overrides and client
  start: (options?: StartPipeline) =>
    unwrap<EngineStatus>(client.POST("/api/v1/pipeline/start", { body: options })),
  stop: () => unwrap<EngineStatus>(client.POST("/api/v1/pipeline/stop")),

  settings: () => unwrap<Settings>(client.GET("/api/v1/settings")),
  updateSettings: (patch: Record<string, unknown>) =>
    unwrap<Settings>(client.PATCH("/api/v1/settings", { body: patch })),

  models: (kind: ModelKind, cameraUid?: string) =>
    unwrap<ModelInfo[]>(
      client.GET("/api/v1/models/{kind}", {
        params: { path: { kind }, query: { camera_uid: cameraUid } },
      }),
    ),
  activeModel: (kind: ModelKind, cameraUid: string) =>
    unwrap<ModelInfo | null>(
      client.GET("/api/v1/models/{kind}/active/{camera_uid}", {
        params: { path: { kind, camera_uid: cameraUid } },
      }),
    ),
  labelModel: (kind: ModelKind, id: string, label: string | null) =>
    unwrap<ModelInfo>(
      client.PATCH("/api/v1/models/{kind}/{model_id}", {
        params: { path: { kind, model_id: id } },
        body: { label },
      }),
    ),
  deleteModel: (kind: ModelKind, id: string) =>
    unwrap<void>(
      client.DELETE("/api/v1/models/{kind}/{model_id}", {
        params: { path: { kind, model_id: id } },
      }),
    ),

  cameraGestures: (cameraUid: string) =>
    unwrap<CameraGestures>(
      client.GET("/api/v1/gestures/{camera_uid}", { params: { path: { camera_uid: cameraUid } } }),
    ),
  trainGestures: (cameraUid: string) =>
    unwrap<JobInfo>(
      client.POST("/api/v1/gestures/{camera_uid}/train", { params: { path: { camera_uid: cameraUid } } }),
    ),

  startRecording: (body: Schemas["StartRecording"]) =>
    unwrap<RecordingInfo>(client.POST("/api/v1/recording", { body })),
  stopRecording: () => unwrap<RecordingInfo | null>(client.POST("/api/v1/recording/stop")),

  cancelJob: (id: string) =>
    unwrap<JobInfo>(client.DELETE("/api/v1/jobs/{job_id}", { params: { path: { job_id: id } } })),

  profiles: () => unwrap<ProfileInfo[]>(client.GET("/api/v1/profiles")),
  createProfile: (name: string, copyFrom?: string) =>
    unwrap<ProfileInfo>(client.POST("/api/v1/profiles", { body: { name, copy_from: copyFrom } })),
  renameProfile: (id: string, name: string) =>
    unwrap<ProfileInfo>(
      client.PATCH("/api/v1/profiles/{profile_id}", { params: { path: { profile_id: id } }, body: { name } }),
    ),
  deleteProfile: (id: string) =>
    unwrap<void>(client.DELETE("/api/v1/profiles/{profile_id}", { params: { path: { profile_id: id } } })),
  activateProfile: (id: string) =>
    unwrap<EngineStatus>(
      client.POST("/api/v1/profiles/{profile_id}/activate", { params: { path: { profile_id: id } } }),
    ),
}

// URL of an API WebSocket on this server
export function socketUrl(path: string, query?: Record<string, string>): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws"
  const search = query ? `?${new URLSearchParams(query)}` : ""
  return `${scheme}://${window.location.host}/api/v1${path}${search}`
}
