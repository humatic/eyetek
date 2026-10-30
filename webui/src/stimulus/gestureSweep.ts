// The gesture calibration animation: a target sweeps from one side of the
// stage and back, with a countdown pause before each sweep. The user performs
// the gesture as the target moves out and relaxes as it returns. Its settings
// (in Eyetek's naming) go into the recording for training; the server's
// defaults for them are in /meta (gesture_calibration).

import type { Schemas } from "@/api/client"

export type Direction = "up" | "down" | "left" | "right"

export interface SweepOptions {
  repeat: number // sweeps per recording
  pauseDur: number // seconds of countdown before each sweep (on average)
  gestDur: number // seconds per sweep, out and back
  countdown: number // extra seconds before the first pause
  // Each pause is scaled by a random factor in [1 - jitter, 1 + jitter], so
  // the user can't anticipate the rhythm
  pauseJitter: number
}

// The server's default sweep, from /meta
export function sweepOptions(defaults: Schemas["GestureCalibrationDefaults"]): SweepOptions {
  return {
    repeat: defaults.repeat,
    pauseDur: defaults.pause_dur,
    gestDur: defaults.gest_dur,
    countdown: defaults.countdown,
    pauseJitter: defaults.pause_jitter,
  }
}

export interface SweepFrame {
  x: number // normalized position, 0..1 (right)
  y: number // 0..1 (down)
  label: string // countdown in the target, or ""
  repetition: number // 1-based sweep (0 during the first countdown)
  done: boolean
}

// Where each direction's sweep starts (s = 0) and turns around (s = 1)
function position(direction: Direction, s: number): [number, number] {
  switch (direction) {
    case "right":
      return [s, 0.5]
    case "left":
      return [1 - s, 0.5]
    case "up":
      return [0.5, 1 - s]
    case "down":
      return [0.5, s]
  }
}

export function createGestureSweep(
  direction: Direction,
  options: SweepOptions,
  random: () => number = Math.random,
) {
  const { repeat, pauseDur, gestDur, countdown, pauseJitter } = options
  const pauses = Array.from(
    { length: repeat },
    () => pauseDur * (1 - pauseJitter + 2 * pauseJitter * random()),
  )
  // When each repetition (its pause, then its sweep) starts, after the countdown
  const starts = [0]
  for (const pause of pauses) starts.push(starts.at(-1)! + pause + gestDur)
  const duration = countdown + starts.at(-1)!

  function frame(t: number): SweepFrame {
    if (t >= duration) {
      const [x, y] = position(direction, 0)
      return { x, y, label: "", repetition: repeat, done: true }
    }
    let label = ""
    let s = 0 // 0 at the start side, 1 at the far side
    let repetition = 0
    if (t < countdown) {
      // Counts down through the first pause too
      label = String(Math.ceil(pauses[0] + countdown - t))
    } else {
      const tc = t - countdown
      let k = 0
      while (k + 1 < starts.length - 1 && tc >= starts[k + 1]) k++
      repetition = k + 1
      const tp = tc - starts[k]
      if (tp < pauses[k]) {
        label = String(Math.ceil(pauses[k] - tp))
      } else {
        // Eased out and back: 0 -> 1 at mid-sweep -> 0
        const t0 = tp - pauses[k]
        s = (0.5 - Math.cos((2 * Math.PI * t0) / gestDur) / 2) ** 2
      }
    }
    const [x, y] = position(direction, s)
    return { x, y, label, repetition, done: false }
  }

  return {
    duration,
    repeat,
    // Recording metadata, as Eyetek's GestureRecordingApp writes it
    settings: {
      mode: direction,
      repeat,
      pause_dur: pauseDur,
      gest_dur: gestDur,
      countdown,
      pause_jitter: pauseJitter,
      pauses: pauses.map((p) => Math.round(p * 1000) / 1000),
    },
    frame,
  }
}
