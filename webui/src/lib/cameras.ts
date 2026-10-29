import type { Camera } from "@/api/client"

// The camera a setting refers to (UID, name, device path or index), as the
// server resolves it; else undefined. No setting means the first camera.
export function findCamera(spec: string | null | undefined, cameras: Camera[]): Camera | undefined {
  if (spec === null || spec === undefined || spec === "") return cameras[0]
  return cameras.find(
    (c) => c.camera_uid === spec || c.name === spec || c.path === spec || String(c.index) === spec,
  )
}

// A camera's angles of view, e.g. "54.4° × 41.9° at 640 × 480"
export function formatFov(fov: { degrees: [number, number]; resolution: [number, number] }) {
  const [h, v] = fov.degrees
  return `${h.toFixed(1)}° × ${v.toFixed(1)}° at ${fov.resolution[0]} × ${fov.resolution[1]}`
}
