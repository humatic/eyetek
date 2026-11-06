import { Minus, Play, Plus } from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { api } from "@/api/client"
import { calibrateTracking, type SessionController, type TrainingProgress } from "@/api/sessions"
import { CameraSelect } from "@/components/CameraSelect"
import { SettingRow, TrainingCard } from "@/components/common"
import { SubflowPage } from "@/components/SubflowPage"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"
import { trackingCameras } from "@/lib/cameras"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"
import { CORNERS, DwellStage, type DwellReport } from "@/stimulus/DwellStage"
import { exitFullscreen, requestFullscreen } from "@/stimulus/fullscreen"
import { getScreenGeometry } from "@/stimulus/geometry"
import { createTargetStream } from "@/stimulus/targetStream"

const ROUNDS = { min: 1, max: 5 }
const SAVED_PAUSE_MS = 1500 // "saved" shows this long before going back

export function TrackingCalibratePage() {
  const navigate = useNavigate()
  const { meta } = useServer()
  const { settings } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  const [cameraUid, setCameraUid] = useState<string>()
  const camera =
    cameras?.find((c) => c.camera_uid === cameraUid) ??
    (settings && cameras ? trackingCameras(settings.tracking.cameras, cameras)[0] : undefined)

  const [preset, setPreset] = useState("default")
  const [rounds, setRounds] = useState(1)
  const [fullscreen, setFullscreen] = useState(true)
  const [phase, setPhase] = useState<"setup" | "dwell" | "training" | "saved">("setup")
  const [session, setSession] = useState(0) // > 0 while a session runs
  const [cameraReady, setCameraReady] = useState(false)
  const [tracking, setTracking] = useState(true)
  const [training, setTraining] = useState<TrainingProgress | null>(null)

  const dwellRef = useRef<DwellReport | null>(null)
  const controllerRef = useRef<(SessionController & { reset(target: number): void }) | null>(null)
  const pushRef = useRef<ReturnType<typeof createTargetStream> | null>(null)
  const targets = useMemo(() => Array.from({ length: rounds }, () => CORNERS).flat(), [rounds])

  // One session per start: camera, dwell routine, training
  useEffect(() => {
    if (!session || !camera) return
    const controller = calibrateTracking({
      camera: camera.camera_uid,
      settings: { repeat: rounds, dwell_preset: preset, fullscreen },
      screen: getScreenGeometry(),
      onState: (state) => setCameraReady(state === "ready"),
      onDwell: (report) => (dwellRef.current = report),
      onTracking: setTracking,
      onTraining: setTraining,
      onSaved: () => {
        setPhase("saved")
        setTimeout(() => navigate("/tracking"), SAVED_PAUSE_MS)
      },
      onError: (detail) => {
        exitFullscreen()
        toast.error("Calibration failed", { description: detail })
        setPhase("setup")
        setSession(0)
      },
    })
    controllerRef.current = controller
    pushRef.current = createTargetStream(controller.sendTarget)
    return () => controller.cancel()
    // The options are fixed for the session's lifetime
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session])

  useEffect(() => exitFullscreen, [])

  const start = () => {
    if (fullscreen) requestFullscreen() // only allowed during the click itself
    setCameraReady(false)
    setTracking(true)
    setTraining(null)
    dwellRef.current = null
    setPhase("dwell")
    setSession((s) => s + 1)
  }

  const cancel = (reason: "cancelled" | "hidden") => {
    controllerRef.current?.cancel()
    exitFullscreen()
    if (reason === "hidden") toast.warning("Calibration stopped: the page was hidden. Start again.")
    setPhase("setup")
    setSession(0)
  }

  if (phase === "dwell") {
    return (
      <DwellStage
        targets={targets}
        cameraReady={cameraReady}
        tracking={tracking}
        wantFullscreen={fullscreen}
        dwellRef={dwellRef}
        onTargetShown={(index) => controllerRef.current?.reset(index)}
        onFrame={({ coord, origin }) => pushRef.current?.(coord, origin)}
        onDone={() => {
          exitFullscreen()
          setPhase("training")
          controllerRef.current?.finish()
        }}
        onCancel={cancel}
      />
    )
  }

  if (phase === "training" || phase === "saved") {
    return (
      <SubflowPage backTo="/tracking" backLabel="Tracking" title="New calibration" description={camera?.name}>
        <TrainingCard
          progress={training}
          saved={phase === "saved"}
          savedText="It's now the active calibration for this camera."
        />
      </SubflowPage>
    )
  }

  return (
    <SubflowPage
      backTo="/tracking"
      backLabel="Tracking"
      title="New calibration"
      description="Teaches Eyetek where you sit relative to the camera and screen."
      footer={
        <Button size="lg" onClick={start} disabled={!camera}>
          <Play aria-hidden />
          Start
        </Button>
      }
    >
      <Card>
        <CardContent className="divide-y">
          <SettingRow label="Camera" htmlFor="camera">
            <CameraSelect id="camera" cameras={cameras} value={camera?.camera_uid} onChange={setCameraUid} />
          </SettingRow>
          <SettingRow
            label="Dwell sensitivity"
            description="How steadily your eyes must hold on each target."
          >
            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Dwell sensitivity">
              {meta?.dwell_presets.map((p) => (
                <Button
                  key={p.id}
                  size="sm"
                  role="radio"
                  aria-checked={preset === p.id}
                  variant={preset === p.id ? "default" : "outline"}
                  onClick={() => setPreset(p.id)}
                >
                  {p.label}
                </Button>
              ))}
            </div>
          </SettingRow>
          <SettingRow label="Rounds" description="Each round shows a target in every corner. More rounds, more accurate.">
            <div className="flex items-center gap-3">
              <Button
                variant="outline"
                size="icon"
                aria-label="Fewer rounds"
                disabled={rounds <= ROUNDS.min}
                onClick={() => setRounds(rounds - 1)}
              >
                <Minus aria-hidden />
              </Button>
              <span className="w-24 text-center tabular-nums" aria-live="polite">
                {rounds} ({rounds * CORNERS.length} targets)
              </span>
              <Button
                variant="outline"
                size="icon"
                aria-label="More rounds"
                disabled={rounds >= ROUNDS.max}
                onClick={() => setRounds(rounds + 1)}
              >
                <Plus aria-hidden />
              </Button>
            </div>
          </SettingRow>
          <SettingRow label="Fullscreen" htmlFor="fullscreen" description="Use the whole screen (recommended).">
            <Switch id="fullscreen" checked={fullscreen} onCheckedChange={setFullscreen} />
          </SettingRow>
        </CardContent>
      </Card>
      <Card className="bg-muted/50">
        <CardContent className="space-y-2">
          <p className="font-medium">How it works</p>
          <p className="text-muted-foreground">
            Sit as you normally would. A circle appears in each corner of the screen: look at the cross in its
            center until the circle shrinks away. Training takes a few seconds afterwards, and the new calibration
            is used right away.
          </p>
        </CardContent>
      </Card>
    </SubflowPage>
  )
}
