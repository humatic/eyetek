import { describe, expect, it } from "vitest"

import { clientName, describeOverrides, isOverridden, overriddenValue } from "./overrides"

describe("overrides", () => {
  const overrides = {
    tracking: { mode: "head", calibrations: { cam1: "model_1_0100.pt" } },
    gestures: { gestures: ["SMILE"] },
  }

  it("finds overridden settings by path", () => {
    expect(isOverridden(overrides, ["tracking", "mode"])).toBe(true)
    expect(isOverridden(overrides, ["tracking", "smoothing"])).toBe(false)
    expect(isOverridden(overrides, ["tracking", "calibrations", "cam1"])).toBe(true)
    expect(isOverridden(overrides, ["tracking", "calibrations", "cam2"])).toBe(false)
    expect(isOverridden(null, ["tracking", "mode"])).toBe(false)
    expect(overriddenValue(overrides, ["tracking", "calibrations", "cam1"])).toBe("model_1_0100.pt")
  })

  it("describes what's overridden", () => {
    expect(describeOverrides(overrides)).toEqual(["the mode", "the calibration", "the reported gestures"])
    expect(describeOverrides({ tracking: { future: 1 } })).toEqual(["tracking future"])
    expect(describeOverrides(null)).toEqual([])
  })

  it("names the client", () => {
    expect(clientName("Keyboard app")).toBe("Keyboard app")
    expect(clientName(null)).toBe("Another app")
    expect(clientName("  ")).toBe("Another app")
  })
})
