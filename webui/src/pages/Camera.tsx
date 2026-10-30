// What's known about one camera: its angles of view (measured with a
// chessboard, or entered) and whether it's built into the screen. Unset
// values are estimated by calibration, and recordings say they're unknown.

import { Check, ExternalLink, Ruler, X } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { useParams } from "react-router"
import { toast } from "sonner"

import { api, type Schemas } from "@/api/client"
import { measureCamera, type FovProgress, type FovResult } from "@/api/sessions"
import { CameraView } from "@/components/CameraView"
import { ErrorAlert, SettingRow } from "@/components/common"
import { SharedBadge } from "@/components/Profiles"
import { SubflowPage } from "@/components/SubflowPage"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Progress } from "@/components/ui/progress"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { formatFov } from "@/lib/cameras"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"

type CameraFov = Schemas["CameraFov"]

// The frame size Eyetek asks cameras for
const DEFAULT_RESOLUTION: [number, number] = [640, 480]

const SOURCES: Record<CameraFov["source"], string> = {
  chessboard: "measured with a chessboard",
  manual: "entered",
}

export function CameraPage() {
  const { uid = "" } = useParams()
  const { data: cameras } = useData(api.cameras, [])
  const { settings, update, saving } = useSettings()
  const camera = cameras?.find((c) => c.camera_uid === uid)
  const known = settings?.cameras[uid]

  const setCamera = (patch: Record<string, unknown>) => update({ cameras: { [uid]: patch } })

  if (cameras && !camera) {
    return (
      <SubflowPage backTo="/monitor" backLabel="Monitor" title="Camera not found">
        <ErrorAlert message="This camera isn't connected." />
      </SubflowPage>
    )
  }

  return (
    <SubflowPage
      backTo="/monitor"
      backLabel="Monitor"
      title={camera?.name ?? "Camera"}
      description="What's known about this camera. Calibration estimates what isn't set, and recordings note it as unknown, so setting these mostly helps when training from many recordings."
    >
      <Card>
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
            Angle of view
            <SharedBadge />
          </CardTitle>
          <CardDescription>
            How wide the camera sees, horizontally and vertically, at a frame size. Most webcams see 50–80° across.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <p>
              {known?.fov ? (
                <>
                  <span className="font-medium">{formatFov(known.fov)}</span>
                  <span className="text-muted-foreground">, {SOURCES[known.fov.source]}</span>
                </>
              ) : (
                <span className="text-muted-foreground">Not set</span>
              )}
            </p>
            {known?.fov && (
              <Button variant="outline" disabled={saving} onClick={() => setCamera({ fov: null })}>
                Clear
              </Button>
            )}
          </div>
          <Measure uid={uid} name={camera?.name ?? "the camera"} onSave={(fov) => setCamera({ fov })} />
          <ManualFov saving={saving} onSave={(fov) => setCamera({ fov })} />
        </CardContent>
      </Card>

      <Card>
        <CardContent>
          <SettingRow
            label="Built into the screen"
            htmlFor="built-in"
            description="Like a laptop's camera: it never moves relative to the screen."
            badge={<SharedBadge />}
          >
            <Select
              value={known?.built_in == null ? "unknown" : known.built_in ? "yes" : "no"}
              onValueChange={(v) => setCamera({ built_in: v === "unknown" ? null : v === "yes" })}
              disabled={!settings || saving}
            >
              <SelectTrigger id="built-in" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="unknown">Not set</SelectItem>
                <SelectItem value="yes">Yes</SelectItem>
                <SelectItem value="no">No</SelectItem>
              </SelectContent>
            </Select>
          </SettingRow>
        </CardContent>
      </Card>
    </SubflowPage>
  )
}

// Measuring with a chessboard held up to the camera
function Measure({ uid, name, onSave }: { uid: string; name: string; onSave: (fov: CameraFov) => void }) {
  const [phase, setPhase] = useState<"idle" | "measuring" | "done">("idle")
  const [ready, setReady] = useState(false)
  const [progress, setProgress] = useState<FovProgress | null>(null)
  const [result, setResult] = useState<FovResult | null>(null)
  const session = useRef<{ cancel(): void } | null>(null)

  useEffect(() => () => session.current?.cancel(), [])

  const start = () => {
    setPhase("measuring")
    setReady(false)
    setProgress(null)
    setResult(null)
    session.current = measureCamera({
      camera: uid,
      onState: (state) => setReady(state === "ready"),
      onProgress: setProgress,
      onResult: (r) => {
        session.current = null
        setResult(r)
        setPhase("done")
      },
      onError: (detail) => {
        session.current = null
        toast.error("Measuring failed", { description: detail })
        setPhase("idle")
      },
    })
  }
  const stop = () => {
    session.current?.cancel()
    session.current = null
    setPhase("idle")
  }

  if (phase === "idle") {
    return (
      <div className="space-y-3 rounded-lg border p-4">
        <p className="font-medium">Measure with a chessboard</p>
        <p className="text-sm text-muted-foreground">
          Open the chessboard on a phone or tablet, or print it. Then hold it up to the camera at different angles
          and distances, holding it still at each, while Eyetek takes views of it. It takes a minute or two, and pauses
          tracking meanwhile.
        </p>
        <div className="flex flex-wrap gap-3">
          <Button variant="outline" asChild>
            <a href="/chessboard" target="_blank" rel="noreferrer">
              <ExternalLink aria-hidden />
              Open the chessboard
            </a>
          </Button>
          <Button onClick={start}>
            <Ruler aria-hidden />
            Measure
          </Button>
        </div>
      </div>
    )
  }

  if (phase === "done" && result) {
    return (
      <div className="space-y-3 rounded-lg border p-4">
        <p>
          Measured: <span className="font-medium">{formatFov(result.fov)}</span>
        </p>
        <p className="text-sm text-muted-foreground">
          {`From ${result.views} views. Fit error ${result.error.toFixed(2)} pixels`}
          {result.error > 1 ? ": high, so measuring again may help, holding the board stiller." : "."}
        </p>
        <div className="flex flex-wrap gap-3">
          <Button
            onClick={() => {
              onSave({ ...result.fov, source: "chessboard" })
              setPhase("idle")
            }}
          >
            <Check aria-hidden />
            Save
          </Button>
          <Button variant="outline" onClick={start}>
            Measure again
          </Button>
          <Button variant="ghost" onClick={() => setPhase("idle")}>
            Discard
          </Button>
        </div>
      </div>
    )
  }

  const views = progress?.views ?? 0
  const needed = progress?.needed ?? 15
  return (
    <div className="space-y-4 rounded-lg border p-4">
      <div className="max-w-xl">
        <CameraView camera={uid} name={name} face={false} pose={false} />
      </div>
      <div className="space-y-2" aria-live="polite">
        <p className={progress?.steady ? "text-success" : progress?.found ? "text-warning" : "text-muted-foreground"}>
          {!ready
            ? "Starting the camera…"
            : progress?.steady
              ? "Got it. Now tilt it, or move it nearer, farther or toward a corner, and hold it still again."
              : progress?.found
                ? "Hold it still."
                : "Hold the whole chessboard in view, flat and still."}
        </p>
        <Progress value={(100 * views) / needed} aria-label="Views taken" />
        <p className="text-sm text-muted-foreground tabular-nums">
          {views} of {needed} views
        </p>
      </div>
      <Button variant="outline" onClick={stop}>
        <X aria-hidden />
        Cancel
      </Button>
    </div>
  )
}

// Entering the angles of view, e.g. from the camera's specifications
function ManualFov({ saving, onSave }: { saving: boolean; onSave: (fov: CameraFov) => void }) {
  const [h, setH] = useState("")
  const [v, setV] = useState("")
  const [w, setW] = useState(String(DEFAULT_RESOLUTION[0]))
  const [hPx, setHPx] = useState(String(DEFAULT_RESOLUTION[1]))
  const values = [h, v, w, hPx].map(Number)
  const valid = values.every((x) => x > 0) && values[0] < 170 && values[1] < 170

  const field = (id: string, label: string, value: string, set: (v: string) => void, unit: string) => (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex items-center gap-2">
        <Input
          id={id}
          type="number"
          inputMode="decimal"
          min={0}
          value={value}
          onChange={(e) => set(e.target.value)}
          className="w-28"
        />
        <span className="text-muted-foreground">{unit}</span>
      </div>
    </div>
  )

  return (
    <div className="space-y-3 rounded-lg border p-4">
      <p className="font-medium">Enter it</p>
      <p className="text-sm text-muted-foreground">
        From the camera's specifications, if they give both angles, or an earlier measurement. Angles depend on the
        frame size, as some cameras crop.
      </p>
      <div className="flex flex-wrap gap-4">
        {field("fov-h", "Horizontal", h, setH, "°")}
        {field("fov-v", "Vertical", v, setV, "°")}
        {field("fov-w", "Frame width", w, setW, "px")}
        {field("fov-hpx", "Frame height", hPx, setHPx, "px")}
      </div>
      <Button
        variant="outline"
        disabled={!valid || saving}
        onClick={() =>
          onSave({
            degrees: [values[0], values[1]],
            resolution: [Math.round(values[2]), Math.round(values[3])],
            source: "manual",
          })
        }
      >
        Save
      </Button>
    </div>
  )
}
