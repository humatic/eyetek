// The target sequence recorded for training the base gaze model: targets
// spread over a grid, each held still for a dwell then moved to the next
// (as the Qt demo's recording app). Positions are normalized (0..1 across
// the stage); the stage maps them to pixels, and records them every frame.
// Training keeps the frames where the target holds still.

import type { Schemas } from "@/api/client"

export type Defaults = Schemas["TargetRecordingDefaults"]

export interface SequenceOptions {
  rows: number
  cols: number
  repeat: number // rounds: targets per cell
  dwell: number // seconds each target holds still
  transit: number // seconds it moves to the next
  countdown: number // seconds before the first
  randomize: boolean // anywhere in the cell, in random order
}

export const GRIDS: [number, number][] = [
  [2, 2],
  [3, 2],
  [3, 3],
  [4, 3],
  [4, 4],
  [5, 4],
  [5, 5],
  [6, 5],
  [6, 6],
  [8, 5],
  [8, 6],
]

export function sequenceOptions(defaults: Defaults): SequenceOptions {
  const { rows, cols, repeat, dwell, transit, countdown, randomize } = defaults
  return { rows, cols, repeat, dwell, transit, countdown, randomize }
}

// The targets' normalized positions, in order. Randomized: anywhere in
// their grid cell, the whole sequence shuffled; else at the cells' centers
// stretched to the stage's edges, row by row, round after round.
export function buildTargets(
  { rows, cols, repeat, randomize }: Pick<SequenceOptions, "rows" | "cols" | "repeat" | "randomize">,
  random: () => number = Math.random,
): [number, number][] {
  const targets: [number, number][] = []
  for (let round = 0; round < repeat; round++) {
    for (let row = 0; row < rows; row++) {
      for (let col = 0; col < cols; col++) {
        if (randomize) {
          targets.push([(col + random()) / cols, (row + random()) / rows])
        } else {
          targets.push([cols > 1 ? col / (cols - 1) : 0.5, rows > 1 ? row / (rows - 1) : 0.5])
        }
      }
    }
  }
  if (randomize) {
    for (let i = targets.length - 1; i > 0; i--) {
      const j = Math.floor(random() * (i + 1))
      ;[targets[i], targets[j]] = [targets[j], targets[i]]
    }
  }
  return targets
}

export interface SequenceFrame {
  index: number // the target being shown (or moved from)
  x: number // normalized position
  y: number
  size: number // 1 = full, shrinking through the dwell
  moving: boolean
  countdown: number | null // seconds left before the first target, if any
  done: boolean
}

// Ease in, ease out
const smoothstep = (t: number) => t * t * (3 - 2 * t)

const MIN_SIZE = 0.25 // of the full size, at the end of a dwell

export function createTargetSequence(
  targets: [number, number][],
  { dwell, transit, countdown }: Pick<SequenceOptions, "dwell" | "transit" | "countdown">,
) {
  const period = dwell + transit
  const duration = countdown + targets.length * period - transit

  const frame = (time: number): SequenceFrame => {
    if (time < countdown) {
      const [x, y] = targets[0] ?? [0.5, 0.5]
      return { index: 0, x, y, size: 1, moving: false, countdown: countdown - time, done: false }
    }
    const t = time - countdown
    const index = Math.floor(t / period)
    if (index >= targets.length || (index === targets.length - 1 && t - index * period >= dwell)) {
      const [x, y] = targets[targets.length - 1] ?? [0.5, 0.5]
      return { index: targets.length - 1, x, y, size: MIN_SIZE, moving: false, countdown: null, done: true }
    }
    const phase = t - index * period
    const [x, y] = targets[index]
    if (phase < dwell) {
      const ratio = phase / dwell
      return { index, x, y, size: 1 - ratio * (1 - MIN_SIZE), moving: false, countdown: null, done: false }
    }
    // Moving to the next target, growing back to full size on the way
    const u = (phase - dwell) / transit
    const v = smoothstep(u)
    const [nx, ny] = targets[index + 1]
    const size = MIN_SIZE + Math.min(1, 1.8 * u) * (1 - MIN_SIZE)
    return { index, x: x + (nx - x) * v, y: y + (ny - y) * v, size, moving: true, countdown: null, done: false }
  }

  return { targets, duration, frame }
}
