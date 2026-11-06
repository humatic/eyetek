// Monitor: the cameras' live video with the face and body landmarks Eyetek
// finds, which cameras stream, and recording. While tracking runs, its
// cameras stream: the tracking camera, the gesture camera if it's another
// one, and any extra cameras chosen here (a setting, kept for next time).

import { Circle, LoaderCircle, Play, SlidersHorizontal, Square } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { api, type Camera, type RecordingInfo } from "@/api/client"
import { CameraView } from "@/components/CameraView"
import { ErrorAlert, PageHeader } from "@/components/common"
import { SharedBadge } from "@/components/Profiles"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { findCamera, formatFov, trackingCameras } from "@/lib/cameras"
import { cn } from "@/lib/utils"
import { useHandingOver } from "@/state/handover"
import { useServer } from "@/state/server"
import { useAction } from "@/state/useAction"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"

export function MonitorPage() {
  const { status } = useServer()
  const pipeline = status?.pipeline
  // A pipeline another page is handing back (e.g. a test just left) is
  // about to stop or change: its cameras aren't shown
  const handingOver = useHandingOver()
  const running = !handingOver && (pipeline?.state === "running" || pipeline?.state === "starting")
  const { pending, run } = useAction()
  const [face, setFace] = useState(true)
  const [pose, setPose] = useState(true)

  const role = (uid: string) => {
    const tracking = pipeline?.tracking_cameras.includes(uid)
    const gestures = pipeline?.gesture_cameras.includes(uid)
    return tracking && gestures ? "Tracking, gestures" : tracking ? "Tracking" : gestures ? "Gestures" : "Extra"
  }
  const streaming = running ? (pipeline?.cameras ?? []) : []

  return (
    <>
      <PageHeader
        title="Monitor"
        description="See what the cameras see, with the face and body landmarks Eyetek finds, and record it."
        actions={
          running && (
            <Button variant="outline" disabled={pending} onClick={() => run(api.stop, "Couldn't stop tracking")}>
              <Square aria-hidden />
              Stop tracking
            </Button>
          )
        }
      />

      {pipeline?.state === "error" && pipeline.error && <ErrorAlert message={pipeline.error} />}

      {running ? (
        <>
          <div className="flex flex-wrap gap-x-8 gap-y-3">
            <label htmlFor="show-face" className="flex items-center gap-3">
              <Switch id="show-face" checked={face} onCheckedChange={setFace} />
              Face landmarks
            </label>
            <label htmlFor="show-pose" className="flex items-center gap-3">
              <Switch id="show-pose" checked={pose} onCheckedChange={setPose} />
              Body landmarks
            </label>
          </div>
          <div className={cn("grid gap-6", streaming.length > 1 ? "md:grid-cols-2" : "max-w-3xl")}>
            {streaming.map((camera) => (
              <figure key={camera.camera_uid} className="space-y-2">
                <CameraView camera={camera.camera_uid} name={camera.name} face={face} pose={pose} />
                <figcaption className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{camera.name}</span>
                  <Badge variant="secondary">{role(camera.camera_uid)}</Badge>
                </figcaption>
              </figure>
            ))}
          </div>
        </>
      ) : handingOver ? (
        <Card>
          <CardContent>
            <p className="flex items-center gap-2 text-muted-foreground">
              <LoaderCircle className="size-5 animate-spin" aria-hidden />
              Waiting for the cameras…
            </p>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="flex flex-col gap-4 sm:flex-row sm:items-center">
            <p className="flex-1 text-muted-foreground">Tracking is stopped. Start it to see the cameras.</p>
            <Button disabled={pending || !pipeline} onClick={() => run(api.start, "Couldn't start tracking")}>
              <Play aria-hidden />
              Start tracking
            </Button>
          </CardContent>
        </Card>
      )}

      <CamerasCard roleOf={running ? role : undefined} />
      <RecordingCard running={running} recording={status?.recording ?? null} />
    </>
  )
}

// Which connected cameras stream: the extra ones are a setting
function CamerasCard({ roleOf }: { roleOf?: (uid: string) => string }) {
  const { settings, update, saving } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  const extra = settings?.extra_cameras ?? []
  const trackingUids = settings && cameras ? trackingCameras(settings.tracking.cameras, cameras).map((c) => c.camera_uid) : []

  const fovOf = (camera: Camera) => settings?.cameras[camera.camera_uid]?.fov
  const isExtra = (camera: Camera) => extra.some((spec) => findCamera(spec, [camera]) !== undefined)
  const setExtra = (camera: Camera, on: boolean) => {
    const others = extra.filter((spec) => findCamera(spec, [camera]) === undefined)
    update({ extra_cameras: on ? [...others, camera.camera_uid] : others })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
          Cameras
          <SharedBadge />
        </CardTitle>
        <CardDescription>
          Tracking streams its cameras, and the gesture cameras if they're others. Turn on more cameras to watch
          and record them too; they don't affect tracking or gestures.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {cameras?.length === 0 && <p className="text-muted-foreground">No cameras found.</p>}
        <ul className="divide-y">
          {cameras?.map((camera) => {
            const role = roleOf?.(camera.camera_uid)
            const fixed = role ? role !== "Extra" : trackingUids.includes(camera.camera_uid)
            const id = `stream-${camera.camera_uid}`
            return (
              <li key={camera.camera_uid} className="flex flex-wrap items-center gap-3 py-3 first:pt-0 last:pb-0">
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{camera.name}</span>
                  <span className="block text-sm text-muted-foreground">
                    {fovOf(camera) ? `Angle of view ${formatFov(fovOf(camera)!)}` : "Angle of view not set"}
                  </span>
                </span>
                <Button variant="ghost" size="sm" asChild>
                  <Link to={`/cameras/${camera.camera_uid}`}>
                    <SlidersHorizontal aria-hidden />
                    Details
                  </Link>
                </Button>
                {fixed ? (
                  <Badge variant="secondary">{role ?? "Tracking"}</Badge>
                ) : (
                  <label htmlFor={id} className="flex items-center gap-2 text-sm">
                    <Switch
                      id={id}
                      checked={isExtra(camera)}
                      onCheckedChange={(on) => setExtra(camera, on)}
                      disabled={!settings || saving}
                    />
                    Stream
                  </label>
                )}
              </li>
            )
          })}
        </ul>
      </CardContent>
    </Card>
  )
}

function RecordingCard({ running, recording }: { running: boolean; recording: RecordingInfo | null }) {
  const { pending, run } = useAction()
  const [note, setNote] = useState("")
  const [plugins, setPlugins] = useState("")
  const [advanced, setAdvanced] = useState(false)
  const [saved, setSaved] = useState<string | null>(null)

  const start = () =>
    run(async () => {
      const paths = plugins
        .split(",")
        .map((p) => p.trim())
        .filter(Boolean)
      await api.startRecording({
        kind: "record",
        extra: note.trim() ? { note: note.trim() } : null,
        plugins: paths.length ? paths : null,
      })
      setSaved(null)
    }, "Couldn't start recording")

  const stop = () =>
    run(async () => {
      const info = await api.stopRecording()
      if (info) setSaved(info.path)
    }, "Couldn't stop recording")

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Recording</CardTitle>
        <CardDescription>
          Records every streaming camera's video, with the landmarks and positions Eyetek finds, into Eyetek's data
          folder.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {recording ? (
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
            <p className="flex flex-1 items-center gap-2" aria-live="polite">
              <span className="size-2.5 animate-pulse rounded-full bg-destructive" aria-hidden />
              Recording since {new Date(recording.started_ms).toLocaleTimeString()}
            </p>
            <Button variant="outline" disabled={pending} onClick={stop}>
              <Square aria-hidden />
              Stop recording
            </Button>
          </div>
        ) : (
          <>
            <div className="space-y-2">
              <Label htmlFor="recording-note">Note (optional)</Label>
              <Input
                id="recording-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="e.g. participant 3, second session"
              />
            </div>
            {advanced ? (
              <div className="space-y-2">
                <Label htmlFor="recording-plugins">Recorder plugins (optional)</Label>
                <Input
                  id="recording-plugins"
                  value={plugins}
                  onChange={(e) => setPlugins(e.target.value)}
                  placeholder="mypackage.module.PluginClass"
                />
                <p className="text-sm text-muted-foreground">
                  Import paths of plugin classes that add data to the recording, separated by commas.
                </p>
              </div>
            ) : (
              <Button variant="ghost" className="-ml-3" onClick={() => setAdvanced(true)}>
                Show advanced options
              </Button>
            )}
            <div className="flex flex-wrap items-center gap-4">
              <Button disabled={pending || !running} onClick={start}>
                <Circle aria-hidden />
                Start recording
              </Button>
              {!running && <span className="text-muted-foreground">Start tracking to record.</span>}
            </div>
          </>
        )}
        {saved && !recording && (
          <p className="text-sm text-muted-foreground" aria-live="polite">
            Saved to <code className="break-all">{saved}</code>
          </p>
        )}
      </CardContent>
    </Card>
  )
}
