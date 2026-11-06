import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, CheckCircle2, LoaderCircle, Minus, Play, Plus } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { useNavigate, useParams } from "react-router"
import { toast } from "sonner"

import { api } from "@/api/client"
import { calibrateGesture, type SessionController } from "@/api/sessions"
import { CameraSelect } from "@/components/CameraSelect"
import { ErrorAlert, SettingRow, TrainingCard } from "@/components/common"
import { SubflowPage } from "@/components/SubflowPage"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { findCameras, trackingCameras } from "@/lib/cameras"
import { gestureLabel } from "@/lib/labels"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useGestureTraining } from "@/state/useGestureTraining"
import { useSettings } from "@/state/useSettings"
import { createGestureSweep, sweepOptions, type Direction } from "@/stimulus/gestureSweep"
import { getScreenGeometry } from "@/stimulus/geometry"
import { SweepStage } from "@/stimulus/SweepStage"
import { createTargetStream } from "@/stimulus/targetStream"

const REPEATS = { min: 3, max: 20 }
const SAVED_PAUSE_MS = 1500
const DIRECTION_ICONS = { right: ArrowRight, left: ArrowLeft, up: ArrowUp, down: ArrowDown }

export function GestureCalibratePage() {
  const navigate = useNavigate()
  const { name = "" } = useParams()
  const { meta } = useServer()
  const { settings } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  const gesture = meta?.gestures.find((g) => g.name === name)
  const [cameraUid, setCameraUid] = useState<string>()
  const camera =
    cameras?.find((c) => c.camera_uid === cameraUid) ??
    (settings && cameras
      ? (findCameras(settings.gestures.cameras, cameras)[0] ??
        trackingCameras(settings.tracking.cameras, cameras)[0])
      : undefined)

  const defaults = meta?.gesture_calibration.defaults
  const [chosenRepeat, setRepeat] = useState<number>()
  const repeat = chosenRepeat ?? defaults?.repeat ?? REPEATS.min
  const [phase, setPhase] = useState<"setup" | "record" | "saving" | "recorded" | "training" | "saved">(
    "setup",
  )
  const [sweep, setSweep] = useState<ReturnType<typeof createGestureSweep> | null>(null)
  const [cameraReady, setCameraReady] = useState(false)
  const [tracking, setTracking] = useState(true)
  const controllerRef = useRef<SessionController | null>(null)
  const pushRef = useRef<ReturnType<typeof createTargetStream> | null>(null)

  // Training the camera's model, once the user chooses to
  const { job, train } = useGestureTraining(camera?.camera_uid, (done) => {
    if (phase !== "training") return
    if (done.state === "succeeded") {
      setPhase("saved")
      setTimeout(() => navigate("/gestures"), SAVED_PAUSE_MS)
    } else {
      toast.error("Training failed", { description: done.error ?? undefined })
      setPhase("recorded")
    }
  })
  const startTraining = async () => {
    setPhase("training")
    try {
      await train()
    } catch (e) {
      toast.error("Couldn't start training", { description: (e as Error).message })
      setPhase("recorded")
    }
  }

  // One session per sweep. It only records: training waits until the user
  // asks, so several gestures can be recorded and trained together.
  useEffect(() => {
    if (!sweep || !camera) return
    const controller = calibrateGesture({
      camera: camera.camera_uid,
      gesture: name,
      settings: sweep.settings,
      screen: getScreenGeometry(),
      onState: (state) => setCameraReady(state === "ready"),
      onTracking: setTracking,
      onRecorded: () => setPhase("recorded"),
      onError: (detail) => {
        toast.error("Calibration failed", { description: detail })
        setPhase("setup")
        setSweep(null)
      },
    })
    controllerRef.current = controller
    pushRef.current = createTargetStream(controller.sendTarget)
    return () => controller.cancel()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sweep])

  if (meta && (!gesture || !gesture.trainable || !gesture.direction)) {
    return (
      <SubflowPage backTo="/gestures" backLabel="Gestures" title="Record a gesture">
        <ErrorAlert title="Can't record this gesture" message={`${name} isn't a gesture that can be recorded.`} />
      </SubflowPage>
    )
  }

  const direction = (gesture?.direction ?? "up") as Direction
  const Arrow = DIRECTION_ICONS[direction]
  const action = gesture?.instruction ?? gestureLabel(name)

  const start = () => {
    setCameraReady(false)
    setTracking(true)
    setPhase("record")
    if (!defaults) return
    setSweep(createGestureSweep(direction, { ...sweepOptions(defaults), repeat }))
  }

  if (phase === "record" && sweep) {
    return (
      <SweepStage
        sweep={sweep}
        action={action}
        cameraReady={cameraReady}
        tracking={tracking}
        onFrame={({ coord, origin }) => pushRef.current?.(coord, origin)}
        onDone={() => {
          setPhase("saving")
          controllerRef.current?.finish({ train: false })
        }}
        onCancel={(reason) => {
          controllerRef.current?.cancel()
          if (reason === "hidden") toast.warning("Calibration stopped: the page was hidden. Start again.")
          setPhase("setup")
          setSweep(null)
        }}
      />
    )
  }

  const title = `Record “${gestureLabel(name)}”`

  if (phase === "training" || phase === "saved") {
    return (
      <SubflowPage backTo="/gestures" backLabel="Gestures" title={title} description={camera?.name}>
        <TrainingCard
          progress={job?.step != null ? { step: job.step, total: job.total } : null}
          saved={phase === "saved"}
          savedTitle="Model trained"
          waitingText="Starting…"
          savedText="The camera's gesture model now includes this gesture."
        />
      </SubflowPage>
    )
  }

  if (phase === "saving" || phase === "recorded") {
    const saved = phase === "recorded"
    return (
      <SubflowPage
        backTo="/gestures"
        backLabel="Gestures"
        title={title}
        description={camera?.name}
        footer={
          <>
            <Button size="lg" variant="outline" onClick={() => navigate("/gestures")} disabled={!saved}>
              Record another gesture
            </Button>
            <Button size="lg" onClick={startTraining} disabled={!saved}>
              Train now
            </Button>
          </>
        }
      >
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-xl" aria-live="polite">
              {saved ? (
                <CheckCircle2 className="size-6 text-success" aria-hidden />
              ) : (
                <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
              )}
              {saved ? "Recording saved" : "Saving the recording…"}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-muted-foreground">
            Train the camera's gesture model to start using it. Recording several gestures? Record them all
            first, then train once from the Gestures page.
          </CardContent>
        </Card>
      </SubflowPage>
    )
  }

  return (
    <SubflowPage
      backTo="/gestures"
      backLabel="Gestures"
      title={title}
      description="Record the gesture a few times in time with a moving circle."
      footer={
        <Button size="lg" onClick={start} disabled={!camera || !gesture}>
          <Play aria-hidden />
          Start
        </Button>
      }
    >
      <Card>
        <CardContent className="flex items-center gap-5">
          <span className="flex size-16 shrink-0 items-center justify-center rounded-full bg-accent text-accent-foreground">
            <Arrow className="size-8" aria-hidden />
          </span>
          <div>
            <p className="text-lg font-medium">{action} as the circle moves out,</p>
            <p className="text-muted-foreground">
              and relax as it comes back. Between sweeps, a countdown shows in the circle.
            </p>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardContent className="divide-y">
          <SettingRow label="Camera" htmlFor="camera">
            <CameraSelect id="camera" cameras={cameras} value={camera?.camera_uid} onChange={setCameraUid} />
          </SettingRow>
          <SettingRow label="Repetitions" description="More repetitions make recognition more reliable.">
            <div className="flex items-center gap-3">
              <Button
                variant="outline"
                size="icon"
                aria-label="Fewer repetitions"
                disabled={repeat <= REPEATS.min}
                onClick={() => setRepeat(repeat - 1)}
              >
                <Minus aria-hidden />
              </Button>
              <span className="w-10 text-center tabular-nums" aria-live="polite">
                {repeat}
              </span>
              <Button
                variant="outline"
                size="icon"
                aria-label="More repetitions"
                disabled={repeat >= REPEATS.max}
                onClick={() => setRepeat(repeat + 1)}
              >
                <Plus aria-hidden />
              </Button>
            </div>
          </SettingRow>
        </CardContent>
      </Card>
    </SubflowPage>
  )
}
