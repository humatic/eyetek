import { describe, expect, it } from "vitest"

import { gestureLabel, modelName } from "./labels"

describe("labels", () => {
  it("names gestures", () => {
    expect(gestureLabel("HEAD_TILT_LEFT")).toBe("Head tilt left")
    expect(gestureLabel("SMILE")).toBe("Smile")
  })

  it("names models by label, else date", () => {
    expect(modelName({ id: "m.pt", label: "Desk" })).toBe("Desk")
    expect(modelName({ id: "m.pt", created_ms: null })).toBe("Unknown date")
  })
})
