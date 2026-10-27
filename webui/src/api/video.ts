// Live video of one camera, with the landmarks Eyetek finds in each frame
// (WebSocket /api/v1/video; eyetek/api/video.py describes the format).
// Reconnects while the server restarts; frames only come while tracking runs.

import { socketUrl } from "./client"

export type Point = [number, number] // normalized: 0 to 1 across the frame

export interface VideoFrame {
  camera: string
  timestamp: number
  width: number
  height: number
  face?: Point[] | null // null: no face in this frame
  pose?: Point[] | null
  image: ImageBitmap // the receiver closes it once drawn
}

export interface VideoOptions {
  face: boolean
  pose: boolean
  fps?: number
}

const RETRY_MS = 2000

// A message's parts: a 4-byte big-endian length, a JSON header of that
// length, then the JPEG
export function splitMessage(data: ArrayBuffer) {
  const length = new DataView(data).getUint32(0)
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, length)))
  return { header: header as Omit<VideoFrame, "image">, jpeg: new Uint8Array(data, 4 + length) }
}

async function decode(data: ArrayBuffer): Promise<VideoFrame> {
  const { header, jpeg } = splitMessage(data)
  const image = await createImageBitmap(new Blob([jpeg], { type: "image/jpeg" }))
  return { ...header, image }
}

// Calls onFrame with each frame; returns a function that stops watching
export function watchVideo(camera: string, options: VideoOptions, onFrame: (frame: VideoFrame) => void) {
  let ws: WebSocket | null = null
  let stopped = false
  let retry: ReturnType<typeof setTimeout> | undefined
  let decoding = false
  let waiting: ArrayBuffer | null = null

  // One frame at a time; if frames come faster, only the newest waits
  const take = async (data: ArrayBuffer) => {
    if (decoding) {
      waiting = data
      return
    }
    decoding = true
    let next: ArrayBuffer | null = data
    while (next && !stopped) {
      try {
        const frame = await decode(next)
        if (stopped) frame.image.close()
        else onFrame(frame)
      } catch {
        // a damaged frame: skip it
      }
      next = waiting
      waiting = null
    }
    decoding = false
  }

  const connect = () => {
    const landmarks = [options.face && "face", options.pose && "pose"].filter(Boolean).join(",")
    const query: Record<string, string> = { camera, fps: String(options.fps ?? 15) }
    if (landmarks) query.landmarks = landmarks
    ws = new WebSocket(socketUrl("/video", query))
    ws.binaryType = "arraybuffer"
    ws.onmessage = (message) => {
      if (message.data instanceof ArrayBuffer) void take(message.data)
    }
    ws.onclose = () => {
      if (!stopped) retry = setTimeout(connect, RETRY_MS)
    }
  }

  connect()
  return () => {
    stopped = true
    clearTimeout(retry)
    ws?.close()
  }
}
