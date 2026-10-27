// A camera's live video, with the face and pose landmarks drawn over it.

import { useEffect, useRef, useState } from "react"

import { watchVideo, type Point, type VideoFrame } from "@/api/video"

const FACE_COLOR = "#ef4444"
const POSE_COLOR = "#22c55e"
const OUTLINE = "rgba(0, 0, 0, 0.7)"

function drawPoints(ctx: CanvasRenderingContext2D, points: Point[], radius: number, color: string, w: number, h: number) {
  ctx.fillStyle = color
  ctx.strokeStyle = OUTLINE
  ctx.lineWidth = radius * 0.6
  for (const [x, y] of points) {
    ctx.beginPath()
    ctx.arc(x * w, y * h, radius, 0, 2 * Math.PI)
    ctx.stroke()
    ctx.fill()
  }
}

function draw(canvas: HTMLCanvasElement, frame: VideoFrame) {
  const ctx = canvas.getContext("2d")
  if (!ctx) return
  const { width: w, height: h } = canvas
  ctx.drawImage(frame.image, 0, 0, w, h)
  const scale = w / 640 // sizes suit a 640-pixel-wide frame
  if (frame.pose) drawPoints(ctx, frame.pose, 4 * scale, POSE_COLOR, w, h)
  if (frame.face) drawPoints(ctx, frame.face, 1.6 * scale, FACE_COLOR, w, h)
}

export function CameraView({
  camera,
  name,
  face,
  pose,
}: {
  camera: string
  name: string
  face: boolean
  pose: boolean
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [aspect, setAspect] = useState(4 / 3)
  const [fps, setFps] = useState(0)
  const [live, setLive] = useState(false)

  useEffect(() => {
    let frames = 0
    let lastAt = 0
    let wasLive = false
    const stop = watchVideo(camera, { face, pose }, (frame) => {
      const canvas = canvasRef.current
      if (canvas) {
        if (canvas.width !== frame.width || canvas.height !== frame.height) {
          canvas.width = frame.width
          canvas.height = frame.height
          setAspect(frame.width / frame.height)
        }
        draw(canvas, frame)
      }
      frame.image.close()
      frames += 1
      lastAt = performance.now()
      if (!wasLive) {
        wasLive = true
        setLive(true)
      }
    })
    // Frame rate and liveness, once a second rather than per frame
    const timer = setInterval(() => {
      setFps(frames)
      frames = 0
      wasLive = performance.now() - lastAt < 2000
      setLive(wasLive)
    }, 1000)
    return () => {
      clearInterval(timer)
      stop()
    }
  }, [camera, face, pose])

  return (
    <div className="relative overflow-hidden rounded-lg bg-stage" style={{ aspectRatio: aspect }}>
      <canvas
        ref={canvasRef}
        role="img"
        aria-label={`Live video from ${name}`}
        className="size-full"
      />
      {live ? (
        <span className="absolute right-2 bottom-2 rounded bg-black/60 px-2 py-0.5 text-sm text-white tabular-nums">
          {fps} fps
        </span>
      ) : (
        <p className="absolute inset-0 flex items-center justify-center text-stage-foreground">
          Waiting for video…
        </p>
      )}
    </div>
  )
}
