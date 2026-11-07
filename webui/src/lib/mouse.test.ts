import { describe, expect, it } from "vitest"

import type { Schemas } from "@/api/client"

import {
  bindingHint,
  boundGestures,
  combinedParts,
  formatMagnification,
  formatPercent,
  formatSeconds,
  listGestures,
  previewDiameter,
  unseenBindings,
  withReported,
} from "./mouse"

const action = (id: Schemas["MouseAction"], label: string): Schemas["MouseActionMeta"] => ({
  id,
  label,
  description: "",
  kind: "hold",
})
const ACTIONS = [
  action("left_click", "Left click"),
  action("double_click", "Double click"),
  action("right_click", "Right click"),
  action("middle_click", "Middle click"),
  action("scroll", "Scroll"),
  action("pause", "Pause"),
  action("settings", "Settings"),
]
const BINDINGS: Schemas["MouseBindings"] = {
  left_click: "PUCKER",
  double_click: "SMILE",
  right_click: "BLINK_EITHER",
  middle_click: null,
  scroll: null,
  pause: "BROWS_UP",
  settings: null,
}

describe("mouse bindings", () => {
  it("lists the bound gestures in the actions' order", () => {
    expect(boundGestures(BINDINGS, ACTIONS)).toEqual(["PUCKER", "SMILE", "BLINK_EITHER", "BROWS_UP"])
  })

  it("hints why a gesture can't, or shouldn't, be chosen", () => {
    expect(bindingHint("SMILE", "left_click", BINDINGS, ACTIONS, ["SMILE"])).toEqual({
      text: "bound to Double click",
      disabled: true,
    })
    expect(bindingHint("SMILE", "double_click", BINDINGS, ACTIONS, ["SMILE"])).toBeNull() // its own
    expect(bindingHint("SMILE", "double_click", BINDINGS, ACTIONS, [])).toEqual({
      text: "not trained",
      disabled: false,
    })
    expect(bindingHint("SMILE", "double_click", BINDINGS, ACTIONS, null)).toBeNull() // not known yet
    expect(bindingHint("BLINK_LEFT", "scroll", BINDINGS, ACTIONS, ["BLINK_LEFT"])).toBeNull()
    // Bound elsewhere wins over not trained
    expect(bindingHint("SMILE", "left_click", BINDINGS, ACTIONS, [])).toEqual({
      text: "bound to Double click",
      disabled: true,
    })
  })

  it("keeps a combined gesture's parts from another action, and the reverse", () => {
    const parts = combinedParts([
      { name: "BLINK_EITHER", components: ["BLINK_LEFT", "BLINK_RIGHT"] },
      { name: "SMILE", components: [] },
    ])
    expect(parts).toEqual({ BLINK_EITHER: ["BLINK_LEFT", "BLINK_RIGHT"] })
    expect(bindingHint("BLINK_LEFT", "scroll", BINDINGS, ACTIONS, null, parts)).toEqual({
      text: "fires with Blink either (Right click)",
      disabled: true,
    })
    const left = { ...BINDINGS, right_click: null, middle_click: "BLINK_LEFT" as const }
    expect(bindingHint("BLINK_EITHER", "scroll", left, ACTIONS, null, parts)).toEqual({
      text: "fires with Blink left (Middle click)",
      disabled: true,
    })
    expect(bindingHint("BLINK_EITHER", "right_click", BINDINGS, ACTIONS, null, parts)).toBeNull() // its own
  })

  it("lists a gesture bound twice once", () => {
    expect(boundGestures({ ...BINDINGS, middle_click: "PUCKER" }, ACTIONS)).toEqual([
      "PUCKER",
      "SMILE",
      "BLINK_EITHER",
      "BROWS_UP",
    ])
  })

  it("finds the bound gestures the mouse won't see", () => {
    expect(unseenBindings(["PUCKER", "SMILE", "BROWS_UP"], ["PUCKER", "SMILE"], ["PUCKER"])).toEqual({
      untrained: ["BROWS_UP"],
      unreported: ["SMILE"],
    })
  })

  it("reports more gestures, every available one as null", () => {
    expect(withReported(["PUCKER"], ["SMILE"], ["PUCKER", "SMILE", "BLINK_LEFT"])).toEqual([
      "PUCKER",
      "SMILE",
    ])
    expect(withReported(["PUCKER", "SMILE"], ["SMILE"], ["PUCKER", "SMILE", "BLINK_LEFT"])).toEqual([
      "PUCKER",
      "SMILE",
    ])
    expect(withReported(["PUCKER"], ["SMILE"], ["PUCKER", "SMILE"])).toBeNull()
  })

  it("lists gestures by name", () => {
    expect(listGestures([])).toBe("")
    expect(listGestures(["SMILE"])).toBe("Smile")
    expect(listGestures(["SMILE", "PUCKER"])).toBe("Smile and Pucker")
    expect(listGestures(["SMILE", "PUCKER", "BLINK_EITHER"])).toBe("Smile, Pucker and Blink either")
  })
})

describe("cursor preview", () => {
  it("shows the circle at its size, scaled down to fit", () => {
    expect(previewDiameter(25, 40, 160)).toEqual({ px: 100, scale: 1 })
    expect(previewDiameter(100, 40, 160)).toEqual({ px: 160, scale: 0.4 })
    expect(previewDiameter(25, 0, 160)).toEqual({ px: 0, scale: 1 }) // no density yet
  })
})

describe("mouse readouts", () => {
  it("format seconds, percentages and magnifications", () => {
    expect(formatSeconds(1000)).toBe("1.0 s")
    expect(formatSeconds(300)).toBe("0.3 s")
    expect(formatPercent(0.35)).toBe("35%")
    expect(formatPercent(1)).toBe("100%")
    expect(formatMagnification(3)).toBe("3×")
    expect(formatMagnification(1.5)).toBe("1.5×")
  })
})
