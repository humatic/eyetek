import { describe, expect, it } from "vitest"

import type { GestureMeta, Settings } from "@/api/client"

import { availableGestures, groupedGestures, reportedGestures } from "./gestures"

const gesture = (name: string, group: string, components: string[] = []): GestureMeta => ({
  name,
  group,
  source: group === "shoulders" ? "pose" : "face",
  trainable: components.length === 0,
  components,
  direction: null,
  instruction: null,
})

const GESTURES = [
  gesture("BLINK_LEFT", "eyes_brows"),
  gesture("BLINK_RIGHT", "eyes_brows"),
  gesture("BLINK_EITHER", "eyes_brows", ["BLINK_LEFT", "BLINK_RIGHT"]),
  gesture("SMILE", "mouth"),
  gesture("SHOULDER_UP_LEFT", "shoulders"),
]
const withReported = (gestures: string[] | null) => ({ gestures: { gestures } }) as unknown as Settings

describe("available gestures", () => {
  it("are the trained ones, and combined ones with a trained part", () => {
    expect(availableGestures(GESTURES, ["BLINK_LEFT"])).toEqual(["BLINK_LEFT", "BLINK_EITHER"])
    expect(availableGestures(GESTURES, ["SMILE"])).toEqual(["SMILE"])
    expect(availableGestures(GESTURES, [])).toEqual([])
  })
})

describe("reported gestures", () => {
  it("are every available one when the setting is null", () => {
    expect(reportedGestures(withReported(null), ["SMILE", "BLINK_LEFT"])).toEqual(["SMILE", "BLINK_LEFT"])
  })

  it("are the chosen ones that are available", () => {
    expect(reportedGestures(withReported(["SMILE", "PUCKER"]), ["SMILE", "BLINK_LEFT"])).toEqual(["SMILE"])
    expect(reportedGestures(withReported([]), ["SMILE"])).toEqual([])
  })
})

describe("grouped gestures", () => {
  it("follows the groups' order, unnamed groups next, combined ones last", () => {
    const groups = groupedGestures(GESTURES, [{ name: "mouth" }, { name: "eyes_brows" }, { name: "head" }])
    expect(groups.map((g) => g.label)).toEqual(["Mouth", "Eyes and brows", "Shoulders", "Combined"])
    expect(groups[1].gestures.map((g) => g.name)).toEqual(["BLINK_LEFT", "BLINK_RIGHT"])
    expect(groups[3].gestures.map((g) => g.name)).toEqual(["BLINK_EITHER"])
  })

  it("is empty without gestures", () => {
    expect(groupedGestures([], [{ name: "mouth" }])).toEqual([])
  })
})
