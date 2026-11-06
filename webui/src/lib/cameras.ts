import type { Camera } from "@/api/client"

// The camera a setting refers to (UID, name, device path or index), as the
// server resolves it; else undefined. No setting means the first camera.
export function findCamera(spec: string | null | undefined, cameras: Camera[]): Camera | undefined {
  if (spec === null || spec === undefined || spec === "") return cameras[0]
  return cameras.find(
    (c) => c.camera_uid === spec || c.name === spec || c.path === spec || String(c.index) === spec,
  )
}

// The cameras a list of settings refers to, those connected, in order and
// without repeats (as the server resolves them)
export function findCameras(specs: string[] | null | undefined, cameras: Camera[]): Camera[] {
  const found: Camera[] = []
  for (const spec of specs ?? []) {
    const camera = findCamera(spec, cameras)
    if (camera && !found.includes(camera)) found.push(camera)
  }
  return found
}

// The tracking cameras the settings give, as the server resolves them: those
// connected, else the first camera
export function trackingCameras(specs: string[] | null | undefined, cameras: Camera[]): Camera[] {
  const found = findCameras(specs, cameras)
  return found.length ? found : cameras.slice(0, 1)
}

// A camera's angles of view, e.g. "54.4° × 41.9° at 640 × 480"
export function formatFov(fov: { degrees: [number, number]; resolution: [number, number] }) {
  const [h, v] = fov.degrees
  return `${h.toFixed(1)}° × ${v.toFixed(1)}° at ${fov.resolution[0]} × ${fov.resolution[1]}`
}
