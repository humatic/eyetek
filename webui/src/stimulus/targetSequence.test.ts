import { describe, expect, it } from "vitest"

import { buildTargets, createTargetSequence, sequenceOptions } from "./targetSequence"

describe("buildTargets", () => {
  it("places the cells' centers across the stage, round by round", () => {
    const targets = buildTargets({ rows: 2, cols: 3, repeat: 2, randomize: false })
    expect(targets).toHaveLength(12)
    expect(targets.slice(0, 6)).toEqual([
      [0, 0],
      [0.5, 0],
      [1, 0],
      [0, 1],
      [0.5, 1],
      [1, 1],
    ])
    expect(targets.slice(6)).toEqual(targets.slice(0, 6))
    expect(buildTargets({ rows: 1, cols: 1, repeat: 1, randomize: false })).toEqual([[0.5, 0.5]])
  })

  it("randomizes within each cell, and the order", () => {
    let n = 0
    const random = () => (n++ % 10) / 10 // 0, 0.1, ... 0.9, 0, ...
    const targets = buildTargets({ rows: 2, cols: 2, repeat: 1, randomize: true }, random)
    expect(targets).toHaveLength(4)
    // Every cell has one target, somewhere inside it
    const cells = targets.map(([x, y]) => `${Math.floor(x * 2)},${Math.floor(y * 2)}`).sort()
    expect(cells).toEqual(["0,0", "0,1", "1,0", "1,1"])
    for (const [x, y] of targets) {
      expect(x).toBeGreaterThanOrEqual(0)
      expect(x).toBeLessThan(1)
      expect(y).toBeGreaterThanOrEqual(0)
      expect(y).toBeLessThan(1)
    }
  })
})

describe("createTargetSequence", () => {
  const targets: [number, number][] = [
    [0, 0],
    [1, 0],
    [1, 1],
  ]
  const sequence = createTargetSequence(targets, { dwell: 2, transit: 1, countdown: 3 })

  it("counts down, holds each target, moves between them, then finishes", () => {
    expect(sequence.duration).toBe(3 + 3 * 3 - 1)
    expect(sequence.frame(0)).toMatchObject({ index: 0, x: 0, y: 0, size: 1, countdown: 3, moving: false })
    expect(sequence.frame(2.5).countdown).toBeCloseTo(0.5)
    // The first dwell: still, shrinking
    expect(sequence.frame(3)).toMatchObject({ index: 0, x: 0, y: 0, size: 1, countdown: null, moving: false })
    expect(sequence.frame(4).size).toBeCloseTo(0.625)
    expect(sequence.frame(4.99).size).toBeCloseTo(0.25, 1)
    // The transit to the second: halfway at its middle, growing back
    const mid = sequence.frame(3 + 2 + 0.5)
    expect(mid).toMatchObject({ index: 0, moving: true, y: 0 })
    expect(mid.x).toBeCloseTo(0.5)
    expect(mid.size).toBeCloseTo(0.925)
    expect(sequence.frame(3 + 2 + 0.99).x).toBeCloseTo(1, 2)
    expect(sequence.frame(6)).toMatchObject({ index: 1, x: 1, y: 0, size: 1, moving: false })
    // The last target's dwell ends it: no transit after it
    expect(sequence.frame(3 + 2 * 3 + 1.9)).toMatchObject({ index: 2, x: 1, y: 1, done: false })
    expect(sequence.frame(3 + 2 * 3 + 2)).toMatchObject({ index: 2, x: 1, y: 1, done: true })
    expect(sequence.frame(100).done).toBe(true)
  })

  it("takes the server's defaults from /meta", () => {
    const options = sequenceOptions({
      rows: 3,
      cols: 4,
      repeat: 2,
      dwell: 2.5,
      transit: 0.7,
      countdown: 3,
      randomize: true,
      fullscreen: true,
    })
    expect(options).toEqual({ rows: 3, cols: 4, repeat: 2, dwell: 2.5, transit: 0.7, countdown: 3, randomize: true })
  })
})
