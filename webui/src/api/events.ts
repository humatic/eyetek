// The server's event stream (WebSocket /api/v1/events), reconnecting while
// the server restarts or is briefly unreachable.

import { useEffect, useRef } from "react"

import { socketUrl, type Schemas } from "./client"

export type EventType =
  | "position"
  | "gesture"
  | "raw_position"
  | "raw_gesture"
  | "target"
  | "stream"
  | "joystick"
  | "status"
  | "job"
  | "settings"

export type ServerEvent =
  | Schemas["PositionEvent"]
  | Schemas["GestureEvent"]
  | Schemas["RawPositionEvent"]
  | Schemas["RawGestureEvent"]
  | Schemas["TargetEventModel"]
  | Schemas["StreamSampleEvent"]
  | Schemas["JoystickEvent"]
  | Schemas["StatusEvent"]
  | Schemas["JobEvent"]
  | Schemas["SettingsEvent"]

const RETRY_MS = [500, 1000, 2000, 4000]

export interface Subscription {
  close(): void
}

// Calls onEvent for each event of the given types, and onConnected(true |
// false) as the connection comes and goes. Returns a handle to stop.
export function subscribe(
  types: EventType[],
  onEvent: (event: ServerEvent) => void,
  onConnected?: (connected: boolean) => void,
): Subscription {
  let ws: WebSocket | null = null
  let closed = false
  let attempt = 0
  let timer: ReturnType<typeof setTimeout> | undefined

  const connect = () => {
    ws = new WebSocket(socketUrl("/events", { types: types.join(",") }))
    ws.onopen = () => {
      attempt = 0
      onConnected?.(true)
    }
    ws.onmessage = (message) => {
      try {
        onEvent(JSON.parse(message.data) as ServerEvent)
      } catch (e) {
        console.error("Bad event", e)
      }
    }
    ws.onclose = () => {
      onConnected?.(false)
      if (closed) return
      timer = setTimeout(connect, RETRY_MS[Math.min(attempt++, RETRY_MS.length - 1)])
    }
  }
  connect()

  return {
    close() {
      closed = true
      clearTimeout(timer)
      ws?.close()
    },
  }
}

// Subscribes while the component is mounted. The handler may change on
// every render; only `types` (compared by value) reconnects.
export function useEvents(
  types: EventType[],
  onEvent: (event: ServerEvent) => void,
  onConnected?: (connected: boolean) => void,
) {
  const handlers = useRef({ onEvent, onConnected })
  useEffect(() => {
    handlers.current = { onEvent, onConnected }
  })
  const key = types.join(",")
  useEffect(() => {
    const subscription = subscribe(
      key.split(",") as EventType[],
      (event) => handlers.current.onEvent(event),
      (connected) => handlers.current.onConnected?.(connected),
    )
    return () => subscription.close()
  }, [key])
}
