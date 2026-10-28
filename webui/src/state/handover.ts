// Pages that run the pipeline for themselves (the tests, calibration
// sessions) hand it back as they finish: the server stops it, or restores
// what ran before. Until the server reports that, the status still shows
// their pipeline, so pages that show its cameras (Monitor) wait for it.

import { useSyncExternalStore } from "react"

import type { EngineStatus } from "@/api/client"

type Pipeline = EngineStatus["pipeline"]

const TIMEOUT_MS = 5000 // in case the change never shows (e.g. no restart)

let latest: Pipeline | null = null
let pending: { startedMs: number | null | undefined; timer: ReturnType<typeof setTimeout> } | null = null
const listeners = new Set<() => void>()

function settle() {
  if (!pending) return
  clearTimeout(pending.timer)
  pending = null
  listeners.forEach((listener) => listener())
}

// Call as the pipeline is handed back (before stopping or restoring it)
export function handOverPipeline() {
  if (!latest || (latest.state !== "running" && latest.state !== "starting")) return
  if (pending) clearTimeout(pending.timer)
  pending = { startedMs: latest.started_ms, timer: setTimeout(settle, TIMEOUT_MS) }
  listeners.forEach((listener) => listener())
}

// Each status from the server: the handover is done once the pipeline has
// stopped or been restarted
export function notePipeline(pipeline: Pipeline) {
  latest = pipeline
  if (!pending) return
  if (pipeline.state === "stopped" || pipeline.state === "error" || pipeline.started_ms !== pending.startedMs) {
    settle()
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

// True while a pipeline is being handed back
export function useHandingOver() {
  return useSyncExternalStore(subscribe, () => pending !== null)
}
