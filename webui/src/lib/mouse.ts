// Eyetek Mouse's settings (the `mouse` section): which gesture triggers which
// of its actions, and what the settings page says about them.

import type { Schemas } from "@/api/client"

import { gestureLabel } from "./labels"

export type MouseSettings = Schemas["MouseSettings"]
export type MouseBindings = Schemas["MouseBindings"]
export type MouseAction = Schemas["MouseAction"]
export type MouseActionMeta = Schemas["MouseActionMeta"]

// The gestures bound to an action, in the actions' order
export function boundGestures(bindings: MouseBindings, actions: MouseActionMeta[]) {
  const bound: string[] = []
  for (const action of actions) {
    const gesture = bindings[action.id]
    if (gesture && !bound.includes(gesture)) bound.push(gesture)
  }
  return bound
}

export interface BindingHint {
  text: string
  disabled: boolean // the gesture can't be chosen here
}

// A gesture and, for a combined one, its parts: what fires when it does
// (`components`: each combined gesture's parts, from the gestures' meta)
function claims(gesture: string, components: Record<string, string[]>) {
  return [gesture, ...(components[gesture] ?? [])]
}

// What an action's menu says about a gesture: that another action has it,
// or a gesture that fires with it (so it can't be chosen here, as the server
// would refuse), or that it isn't trained. `available` is null until the
// trained gestures are known.
export function bindingHint(
  gesture: string,
  action: MouseAction,
  bindings: MouseBindings,
  actions: MouseActionMeta[],
  available: string[] | null,
  components: Record<string, string[]> = {},
): BindingHint | null {
  const mine = claims(gesture, components)
  for (const other of actions) {
    const bound = bindings[other.id]
    if (other.id === action || !bound) continue
    if (bound === gesture) return { text: `bound to ${other.label}`, disabled: true }
    if (claims(bound, components).some((g) => mine.includes(g))) {
      return { text: `fires with ${gestureLabel(bound)} (${other.label})`, disabled: true }
    }
  }
  if (available && !available.includes(gesture)) return { text: "not trained", disabled: false }
  return null
}

// The bound gestures the mouse won't get: those not trained, and those
// trained but not reported
export function unseenBindings(bound: string[], available: string[], reported: string[]) {
  return {
    untrained: bound.filter((g) => !available.includes(g)),
    unreported: bound.filter((g) => available.includes(g) && !reported.includes(g)),
  }
}

// Each combined gesture's parts, by name
export function combinedParts(gestures: { name: string; components: string[] }[]) {
  return Object.fromEntries(gestures.filter((g) => g.components.length).map((g) => [g.name, g.components]))
}

// The gestures to report once these are added: null (all) when every
// available gesture is, so newly trained ones are included too
export function withReported(reported: string[], add: string[], available: string[]): string[] | null {
  const next = [...reported, ...add.filter((g) => !reported.includes(g))]
  return available.every((g) => next.includes(g)) ? null : next
}

// "Smile", "Smile and Pucker", "Smile, Pucker and Blink either"
export function listGestures(names: string[]) {
  const labels = names.map(gestureLabel)
  if (labels.length <= 1) return labels.join("")
  return `${labels.slice(0, -1).join(", ")} and ${labels[labels.length - 1]}`
}

// The circle in the cursor preview: its diameter in this page's pixels,
// scaled down (scale < 1) when it wouldn't fit
export function previewDiameter(diameterMm: number, pxPerCm: number, maxPx: number) {
  const real = (diameterMm / 10) * pxPerCm
  const px = Math.min(real, maxPx)
  return { px, scale: real > 0 ? px / real : 1 }
}

// "1.0 s"
export function formatSeconds(ms: number) {
  return `${(ms / 1000).toFixed(1)} s`
}

// "35%"
export function formatPercent(fraction: number) {
  return `${Math.round(fraction * 100)}%`
}

// "3×", "1.5×"
export function formatMagnification(factor: number) {
  return `${Number.isInteger(factor) ? factor : factor.toFixed(1)}×`
}
