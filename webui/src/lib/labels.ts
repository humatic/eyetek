// Human-readable names for what the API reports by id.

import type { Schemas } from "@/api/client"

// "HEAD_TILT_LEFT" -> "Head tilt left"
export function gestureLabel(name: string) {
  const words = name.toLowerCase().split("_")
  return [words[0][0].toUpperCase() + words[0].slice(1), ...words.slice(1)].join(" ")
}

const GROUPS: Record<string, string> = {
  eyes_brows: "Eyes and brows",
  mouth: "Mouth",
  head: "Head",
  shoulders: "Shoulders",
}

export function groupLabel(name: string) {
  return GROUPS[name] ?? gestureLabel(name.toUpperCase())
}

export const TRACK_MODE_DESCRIPTIONS: Record<string, string> = {
  head_eyes: "Head movement steers, eye movement refines. Steady and precise.",
  head: "Only head movement steers the cursor.",
  eyes: "Only eye movement steers the cursor. Fast, but less accurate.",
  body: "Lean your body to push the cursor, like a joystick. No calibration needed.",
}

// What measures the body joystick's lean (tracking.joystick.landmarks)
export const LEAN_SOURCES: Record<Schemas["JoystickSettings"]["landmarks"], string> = {
  face: "Head pose (recommended)",
  head: "Head landmarks",
  head_shoulders: "Head and shoulder landmarks",
  shoulders: "Shoulder landmarks",
}

export function formatDate(ms?: number | null) {
  if (!ms) return "Unknown date"
  return new Date(ms).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

// A calibration's display name: its label, else its date
export function modelName(model: { label?: string | null; created_ms?: number | null; id: string }) {
  return model.label || formatDate(model.created_ms)
}
