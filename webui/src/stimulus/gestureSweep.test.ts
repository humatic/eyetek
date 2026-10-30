import { describe, expect, it } from "vitest"

import { createGestureSweep, sweepOptions } from "./gestureSweep"

describe("createGestureSweep", () => {
  const sweep = createGestureSweep("up", { repeat: 2, pauseDur: 2, gestDur: 1, countdown: 3, pauseJitter: 0 })

  it("counts down, sweeps out and back, then finishes", () => {
    expect(sweep.duration).toBe(3 + 2 * 3)
    expect(sweep.frame(0)).toMatchObject({ label: "5", repetition: 0, x: 0.5, y: 1 })
    expect(sweep.frame(3.5)).toMatchObject({ label: "2", repetition: 1 })
    // Mid-sweep: the far side (the top, for "up")
    expect(sweep.frame(3 + 2 + 0.5).y).toBeCloseTo(0)
    expect(sweep.frame(3 + 3 + 0.5)).toMatchObject({ repetition: 2, label: "2" })
    expect(sweep.frame(100)).toMatchObject({ done: true })
  })

  it("records Eyetek's settings, with randomized pauses", () => {
    const jittery = createGestureSweep(
      "left",
      { repeat: 3, pauseDur: 2, gestDur: 1, countdown: 3, pauseJitter: 0.2 },
      () => 1,
    )
    expect(jittery.settings).toMatchObject({ mode: "left", repeat: 3, pause_dur: 2, pause_jitter: 0.2 })
    expect(jittery.settings.pauses).toEqual([2.4, 2.4, 2.4])
  })
})

describe("sweepOptions", () => {
  it("takes the server's defaults from /meta", () => {
    const options = sweepOptions({
      repeat: 8,
      pause_dur: 2,
      gest_dur: 1,
      countdown: 3,
      pause_jitter: 0.2,
      fullscreen: false,
    })
    expect(options).toEqual({ repeat: 8, pauseDur: 2, gestDur: 1, countdown: 3, pauseJitter: 0.2 })
    expect(createGestureSweep("up", options).settings).toMatchObject({ repeat: 8, gest_dur: 1, countdown: 3 })
  })
})
