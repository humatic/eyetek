// Human-readable names for what the API reports by id.

// "HEAD_TILT_LEFT" -> "Head tilt left"
export function gestureLabel(name: string) {
  const words = name.toLowerCase().split("_")
  return [words[0][0].toUpperCase() + words[0].slice(1), ...words.slice(1)].join(" ")
}

// What to do as the calibration target moves out (and undo as it returns)
const ACTIONS: Record<string, string> = {
  SHOULDER_UP_LEFT: "Raise your left shoulder",
  SHOULDER_UP_RIGHT: "Raise your right shoulder",
  SHOULDER_UP_BOTH: "Raise both shoulders",
  HEAD_TURN_LEFT: "Turn your head left",
  HEAD_TURN_RIGHT: "Turn your head right",
  HEAD_NOD_UP: "Tip your head up",
  HEAD_NOD_DOWN: "Nod your head down",
  HEAD_TILT_LEFT: "Tilt your head left",
  HEAD_TILT_RIGHT: "Tilt your head right",
  BROWS_UP: "Raise your eyebrows",
  BROWS_DOWN: "Lower your eyebrows",
  BLINK_LEFT: "Close your left eye",
  BLINK_RIGHT: "Close your right eye",
  BLINK_BOTH: "Close both eyes",
  PUCKER: "Pucker your lips",
  SMILE: "Smile broadly",
  SMIRK_LEFT: "Smirk to the left",
  SMIRK_RIGHT: "Smirk to the right",
}

export function gestureAction(name: string) {
  return ACTIONS[name] ?? gestureLabel(name)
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
  eyes: "Only eye movement steers the cursor. Fast, but harder to hold still.",
}

export function formatDate(ms?: number | null) {
  if (!ms) return "Unknown date"
  return new Date(ms).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
}

// A calibration's display name: its label, else its date
export function modelName(model: { label?: string | null; created_ms?: number | null; id: string }) {
  return model.label || formatDate(model.created_ms)
}
