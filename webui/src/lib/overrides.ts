// Settings overrides: what an app that started the pipeline changed for its
// run, on top of the saved settings (PipelineStatus.overrides, the same
// shape as the settings, holding only what they change).

export type Overrides = Record<string, unknown> | null | undefined

function lookup(overrides: Overrides, path: string[]): unknown {
  let value: unknown = overrides
  for (const key of path) {
    if (value === null || typeof value !== "object" || !(key in value)) return undefined
    value = (value as Record<string, unknown>)[key]
  }
  return value
}

// Whether the overrides change a setting, by its path (e.g. ["tracking",
// "mode"], or ["tracking", "calibrations", cameraUid])
export function isOverridden(overrides: Overrides, path: string[]) {
  return lookup(overrides, path) !== undefined
}

// The value the overrides give a setting (undefined: not overridden)
export function overriddenValue(overrides: Overrides, path: string[]) {
  return lookup(overrides, path)
}

const SETTING_LABELS: Record<string, string> = {
  "tracking.cameras": "the tracking cameras",
  "tracking.mode": "the mode",
  "tracking.smoothing": "steadiness",
  "tracking.calibrations": "the calibration",
  "gestures.enabled": "gesture detection",
  "gestures.cameras": "the gesture cameras",
  "gestures.gestures": "the reported gestures",
  "gestures.models": "the gesture model",
}

// What the overrides change, in words, e.g. ["the mode", "steadiness"]
export function describeOverrides(overrides: Overrides) {
  const names: string[] = []
  for (const [section, value] of Object.entries(overrides ?? {})) {
    if (value === null || typeof value !== "object") continue
    for (const key of Object.keys(value)) {
      names.push(SETTING_LABELS[`${section}.${key}`] ?? `${section} ${key}`)
    }
  }
  return names
}

// Who started the pipeline, as it named itself
export function clientName(client: string | null | undefined) {
  return client?.trim() || "Another app"
}
