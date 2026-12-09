// What a gesture model can report. Each camera has one gesture model,
// trained from a recording of each gesture; combined gestures (e.g. "blink
// either") have no recording of their own and fire when one of their parts
// does.

import type { GestureMeta, Settings } from "@/api/client"

import { groupLabel } from "./labels"

// Gestures that can be reported given what's trained: trained ones, and
// combined ones with a trained part
export function availableGestures(gestures: GestureMeta[], trained: string[]) {
  return gestures
    .filter((g) => (g.trainable ? trained.includes(g.name) : g.components.some((c) => trained.includes(c))))
    .map((g) => g.name)
}

// The gestures reported: the settings' list, where null means all available
export function reportedGestures(settings: Settings, available: string[]) {
  const chosen = settings.gestures.gestures
  return chosen == null ? available : chosen.filter((g) => available.includes(g))
}

export interface GestureGroup {
  name: string
  label: string
  gestures: GestureMeta[]
}

// The gestures for a menu: by group, in the groups' order (then any group
// the list doesn't name), with the combined ones last in a group of their own
export function groupedGestures(gestures: GestureMeta[], groups: { name: string }[]): GestureGroup[] {
  const names = groups.map((g) => g.name)
  for (const g of gestures) if (g.trainable && !names.includes(g.group)) names.push(g.group)
  const grouped = names.map((name) => ({
    name,
    label: groupLabel(name),
    gestures: gestures.filter((g) => g.trainable && g.group === name),
  }))
  const combined = gestures.filter((g) => !g.trainable)
  if (combined.length) grouped.push({ name: "combined", label: "Combined", gestures: combined })
  return grouped.filter((g) => g.gestures.length > 0)
}
