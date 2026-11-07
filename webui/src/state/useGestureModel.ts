// The gesture model in use: the first gesture camera's (default the first
// tracking camera's), what it was trained on, and what it can report. Loads
// again when another profile becomes active.

import { api, type Camera } from "@/api/client"
import { findCameras, trackingCameras } from "@/lib/cameras"
import { availableGestures } from "@/lib/gestures"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"

export function useGestureModel() {
  const { meta, status, settings } = useServer()
  const { data: cameras } = useData(api.cameras, [])
  // The gesture cameras, default the tracking ones
  let gestureCameras: Camera[] = []
  if (settings && cameras) {
    const chosen = findCameras(settings.gestures.cameras, cameras)
    gestureCameras = chosen.length ? chosen : trackingCameras(settings.tracking.cameras, cameras)
  }
  const camera = gestureCameras[0]
  const profileId = status?.profile.id
  const { data, reload } = useData(
    () => (camera ? api.cameraGestures(camera.camera_uid) : Promise.resolve(null)),
    [camera?.camera_uid, profileId],
  )
  const trained = data?.model?.gestures ?? []
  const available = meta ? availableGestures(meta.gestures, trained) : []
  return { camera, cameras, gestureCameras, data, reload, trained, available }
}
