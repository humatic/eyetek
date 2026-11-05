// Records a sequence of fixed targets on every connected camera, as training
// data for the base gaze model (eyetek train-tracking). Nothing is trained
// here: the recording is kept in the recordings folder.

import { CheckCircle2, LoaderCircle, Minus, Play, Plus } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { Link, useNavigate } from "react-router"
import { toast } from "sonner"

import { api, type RecordingInfo } from "@/api/client"
import { recordTargets, type SessionController } from "@/api/sessions"
import { SettingRow } from "@/components/common"
import { SubflowPage } from "@/components/SubflowPage"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"
import { exitFullscreen, requestFullscreen } from "@/stimulus/fullscreen"
import { getScreenGeometry } from "@/stimulus/geometry"
import { SequenceStage } from "@/stimulus/SequenceStage"
import { GRIDS, buildTargets, createTargetSequence, sequenceOptions } from "@/stimulus/targetSequence"
import { createTargetStream } from "@/stimulus/targetStream"

const ROUNDS = { min: 1, max: 10 }
const DWELL = { min: 1, max: 5, step: 0.5 } // seconds

const gridId = ([cols, rows]: [number, number]) => `${cols}x${rows}`

export function TargetRecordPage() {
  const navigate = useNavigate()
  const { meta } = useServer()
  const { settings } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  const defaults = meta?.target_recording.defaults

  const [chosenGrid, setGrid] = useState<string>()
  const [chosenRounds, setRounds] = useState<number>()
  const [chosenDwell, setDwell] = useState<number>()
  const [chosenRandomize, setRandomize] = useState<boolean>()
  const [chosenFullscreen, setFullscreen] = useState<boolean>()
  const grid = chosenGrid ?? (defaults ? gridId([defaults.cols, defaults.rows]) : gridId(GRIDS[2]))
  const rounds = chosenRounds ?? defaults?.repeat ?? ROUNDS.min
  const dwell = chosenDwell ?? defaults?.dwell ?? 2.5
  const randomize = chosenRandomize ?? defaults?.randomize ?? true
  const fullscreen = chosenFullscreen ?? defaults?.fullscreen ?? true
  const [cols, rows] = GRIDS.find((g) => gridId(g) === grid) ?? GRIDS[2]

  const [phase, setPhase] = useState<"setup" | "record" | "saving" | "saved">("setup")
  const [sequence, setSequence] = useState<ReturnType<typeof createTargetSequence> | null>(null)
  const [cameraReady, setCameraReady] = useState(false)
  const [tracking, setTracking] = useState(true)
  const [recording, setRecording] = useState<RecordingInfo | null>(null)
  const controllerRef = useRef<SessionController | null>(null)
  const pushRef = useRef<ReturnType<typeof createTargetStream> | null>(null)

  // One session per sequence: every connected camera records
  useEffect(() => {
    if (!sequence || !defaults) return
    const options = { ...sequenceOptions(defaults), rows, cols, repeat: rounds, dwell, randomize }
    const controller = recordTargets({
      settings: { ...options, fullscreen },
      screen: getScreenGeometry(),
      onState: (state) => setCameraReady(state === "ready"),
      onTracking: setTracking,
      onSaved: (saved) => {
        setRecording(saved)
        setPhase("saved")
      },
      onError: (detail) => {
        exitFullscreen()
        toast.error("Recording failed", { description: detail })
        setPhase("setup")
        setSequence(null)
      },
    })
    controllerRef.current = controller
    pushRef.current = createTargetStream(controller.sendTarget)
    return () => controller.cancel()
    // The options are fixed for the session's lifetime
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sequence])

  useEffect(() => exitFullscreen, [])

  const start = () => {
    if (!defaults) return
    if (fullscreen) requestFullscreen() // only allowed during the click itself
    setCameraReady(false)
    setTracking(true)
    setRecording(null)
    setPhase("record")
    const options = { ...sequenceOptions(defaults), rows, cols, repeat: rounds, dwell, randomize }
    setSequence(createTargetSequence(buildTargets(options), options))
  }

  const cancel = (reason: "cancelled" | "hidden") => {
    controllerRef.current?.cancel()
    exitFullscreen()
    if (reason === "hidden") toast.warning("Recording stopped: the page was hidden. Start again.")
    setPhase("setup")
    setSequence(null)
  }

  if (phase === "record" && sequence) {
    return (
      <SequenceStage
        sequence={sequence}
        cameraReady={cameraReady}
        tracking={tracking}
        wantFullscreen={fullscreen}
        onFrame={({ coord, origin }) => pushRef.current?.(coord, origin)}
        onDone={() => {
          exitFullscreen()
          setPhase("saving")
          controllerRef.current?.finish()
        }}
        onCancel={cancel}
      />
    )
  }

  if (phase === "saving" || phase === "saved") {
    return (
      <SubflowPage backTo="/tracking" backLabel="Tracking" title="Record targets">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-xl">
              {recording ? (
                <CheckCircle2 className="size-6 text-success" aria-hidden />
              ) : (
                <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
              )}
              {recording ? "Recording saved" : "Saving the recording…"}
            </CardTitle>
          </CardHeader>
          {recording && (
            <CardContent className="space-y-3">
              <p className="text-muted-foreground">
                It's kept with your recordings, for training the base model:
              </p>
              <p className="break-all font-mono text-sm">{recording.path}</p>
              <p className="text-muted-foreground">
                On this computer, <code className="font-mono text-sm">eyetek train-tracking</code> trains on all
                the target recordings there.
              </p>
              <div className="flex flex-wrap gap-3 pt-2">
                <Button onClick={() => setPhase("setup")}>Record another</Button>
                <Button variant="outline" onClick={() => navigate("/tracking")}>
                  Done
                </Button>
              </div>
            </CardContent>
          )}
        </Card>
      </SubflowPage>
    )
  }

  const sizeSet = Boolean(settings?.screen.size_mm)
  const count = rows * cols * rounds
  return (
    <SubflowPage
      backTo="/tracking"
      backLabel="Tracking"
      title="Record targets"
      description="Records you looking at a sequence of targets, as training data for Eyetek's base model."
      footer={
        <Button size="lg" onClick={start} disabled={!defaults || !cameras?.length}>
          <Play aria-hidden />
          Start
        </Button>
      }
    >
      {settings && !sizeSet && (
        <Alert>
          <AlertTitle>Screen size not set</AlertTitle>
          <AlertDescription>
            Without it, the targets' positions in centimeters are guesses, and training refuses the recording
            unless told otherwise. <Link to="/tracking/screen" className="underline">Set the screen size</Link>{" "}
            first.
          </AlertDescription>
        </Alert>
      )}
      <Card>
        <CardContent className="divide-y">
          <SettingRow label="Cameras" description="Every connected camera records.">
            <p className={cameras?.length ? "" : "text-warning"}>
              {cameras ? cameras.map((c) => c.name).join(", ") || "No cameras connected" : "…"}
            </p>
          </SettingRow>
          <SettingRow label="Grid" htmlFor="grid" description="Targets are spread over these columns and rows.">
            <Select value={grid} onValueChange={setGrid}>
              <SelectTrigger id="grid" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {GRIDS.map((g) => (
                  <SelectItem key={gridId(g)} value={gridId(g)}>
                    {g[0]} × {g[1]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </SettingRow>
          <SettingRow label="Rounds" description="Each round shows a target in every cell of the grid.">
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
                {rounds} ({count} targets)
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
          <SettingRow label="Dwell" htmlFor="dwell" description="How long each target holds still.">
            <div className="flex items-center gap-4">
              <Slider
                id="dwell"
                min={DWELL.min}
                max={DWELL.max}
                step={DWELL.step}
                value={[dwell]}
                onValueChange={([v]) => setDwell(v)}
                aria-label="Dwell"
              />
              <span className="w-12 text-right tabular-nums">{dwell.toFixed(1)} s</span>
            </div>
          </SettingRow>
          <SettingRow
            label="Random positions"
            htmlFor="randomize"
            description="Anywhere in each cell, in random order; off: the cells' centers, in order."
          >
            <Switch id="randomize" checked={randomize} onCheckedChange={setRandomize} />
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
            Sit as you normally would. After a countdown, a circle appears and holds still while it shrinks,
            then glides to the next spot: follow it with your eyes, keeping your head as it is. The recording
            takes about {Math.round(count * (dwell + 0.7) + 3)} seconds, and is kept for{" "}
            <code className="font-mono text-sm">eyetek train-tracking</code>. Nothing changes in your tracking.
          </p>
        </CardContent>
      </Card>
    </SubflowPage>
  )
}
