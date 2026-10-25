// Turns rendered target positions into target messages for recording, in
// the shape of Eyetek's TargetEvent: { timestamp, origin, coord, vel }.
//
// - timestamp: this device's clock (ms). The recorder also stamps each event
//   on receipt, and training removes the offset between the two clocks.
// - origin: the page's top-left corner on the screen (see geometry.ts)
// - coord: the target's position in pixels within the page
// - vel: its velocity in pixels per second, from consecutive frames

import type { TargetMessage } from "@/api/sessions"

export function createTargetStream(send: ((target: TargetMessage) => void) | null = null) {
  let prev: { coord: [number, number]; time: number } | null = null

  return function push(coord: [number, number], origin: [number, number]): TargetMessage {
    const now = performance.now()
    let vel: [number, number] = [0, 0]
    if (prev && now > prev.time) {
      const dt = (now - prev.time) / 1000
      vel = [(coord[0] - prev.coord[0]) / dt, (coord[1] - prev.coord[1]) / dt]
    }
    prev = { coord, time: now }
    const target = { timestamp: Date.now(), origin, coord, vel }
    send?.(target)
    return target
  }
}
