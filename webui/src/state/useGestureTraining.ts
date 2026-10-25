// Training a camera's gesture model on the recordings made so far, followed
// through the server's job events (so a training started elsewhere, e.g. on
// another page, shows too).

import { useCallback, useEffect, useRef, useState } from "react"

import { api, type JobInfo } from "@/api/client"
import { useServer } from "@/state/server"

export function useGestureTraining(cameraUid: string | undefined, onDone?: (job: JobInfo) => void) {
  const { jobs, status } = useServer()
  const [started, setStarted] = useState<JobInfo | null>(null)
  const [starting, setStarting] = useState(false)

  // Jobs by id: the latest event of each, else what the status listed
  const known = (id: string) => jobs[id] ?? status?.jobs.find((j) => j.id === id)

  // Follow the camera's running training until it ends, wherever it started
  const listed = (status?.jobs ?? []).filter((j) => !jobs[j.id]) // events are newer
  const running = [...Object.values(jobs), ...listed].find(
    (j) => j.kind === "gesture_training" && j.state === "running" && j.params.camera_uid === cameraUid,
  )
  const [followedId, setFollowedId] = useState<string | null>(null)
  if (running && running.id !== followedId) setFollowedId(running.id)
  const job = followedId ? (known(followedId) ?? (started?.id === followedId ? started : null)) : null
  const current = job && job.params.camera_uid === cameraUid ? job : null

  // Tell the page once when the job ends
  const onDoneRef = useRef(onDone)
  useEffect(() => {
    onDoneRef.current = onDone
  })
  const reported = useRef<string | null>(null)
  useEffect(() => {
    if (current && current.state !== "running" && reported.current !== current.id) {
      reported.current = current.id
      onDoneRef.current?.(current)
    }
  }, [current])

  const train = useCallback(async () => {
    if (!cameraUid) return
    setStarting(true)
    try {
      const job = await api.trainGestures(cameraUid)
      setStarted(job)
      setFollowedId(job.id)
    } finally {
      setStarting(false)
    }
  }, [cameraUid])

  return { job: current, training: starting || current?.state === "running", train }
}
