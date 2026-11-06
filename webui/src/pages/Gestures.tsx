// Gestures: each camera has one gesture model, trained from a recording of
// each gesture (a gesture calibration). Recordings wait until the model is
// trained, so several can be recorded and then trained together. Combined
// gestures (e.g. "blink either") have no recording of their own: they fire
// when one of their parts does.

import { Activity, Check, Dot } from "lucide-react"
import { Link } from "react-router"
import { toast } from "sonner"

import { api, type GestureMeta, type GestureRecording, type Settings } from "@/api/client"
import { CameraChecklist } from "@/components/CameraSelect"
import { PageHeader, SettingRow } from "@/components/common"
import { OverriddenBadge } from "@/components/Overrides"
import { useProfileId } from "@/components/Profiles"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Switch } from "@/components/ui/switch"
import { findCameras, trackingCameras } from "@/lib/cameras"
import { formatDate, gestureLabel, groupLabel } from "@/lib/labels"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useGestureTraining } from "@/state/useGestureTraining"
import { useSettings } from "@/state/useSettings"

// Gestures that can be reported given what's trained: trained ones, and
// combined ones with a trained part
export function availableGestures(gestures: GestureMeta[], trained: string[]) {
  return gestures
    .filter((g) => (g.trainable ? trained.includes(g.name) : g.components.some((c) => trained.includes(c))))
    .map((g) => g.name)
}

// The gestures reported: the settings' list, where null means all available
export function reportedGestures(settings: Settings, available: string[]) {
  const chosen = settings.gestures.gestures
  return chosen == null ? available : chosen.filter((g) => available.includes(g))
}

export function GesturesPage() {
  const { meta } = useServer()
  const profileId = useProfileId()
  const { settings, update, saving } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  // The gesture cameras, default the tracking ones; the model and recordings
  // shown are the first one's
  const gestureCameras =
    settings && cameras
      ? findCameras(settings.gestures.cameras, cameras).length
        ? findCameras(settings.gestures.cameras, cameras)
        : trackingCameras(settings.tracking.cameras, cameras)
      : []
  const camera = gestureCameras[0]
  const { data, reload } = useData(
    () => (camera ? api.cameraGestures(camera.camera_uid) : Promise.resolve(null)),
    [camera?.camera_uid, profileId],
  )
  const model = data?.model
  const trained = model?.gestures ?? []
  const recordings = Object.fromEntries((data?.recordings ?? []).map((r) => [r.gesture, r]))
  const pending = (data?.recordings ?? []).filter((r) => !r.trained)

  const { job, training, train } = useGestureTraining(camera?.camera_uid, (done) => {
    reload()
    if (done.state === "succeeded") toast.success("Gesture model trained")
    else if (done.state === "failed") toast.error("Training failed", { description: done.error ?? undefined })
  })
  const startTraining = () =>
    train().catch((e: Error) => toast.error("Couldn't start training", { description: e.message }))
  const available = meta ? availableGestures(meta.gestures, trained) : []
  const reported = settings ? reportedGestures(settings, available) : []

  const setReported = (name: string, on: boolean) => {
    const next = on ? [...reported, name] : reported.filter((g) => g !== name)
    // All of them: store as "all" (null), so newly trained gestures are
    // included
    const all = available.every((g) => next.includes(g))
    update({ gestures: { gestures: all ? null : next } })
  }

  return (
    <>
      <PageHeader
        title="Gestures"
        description="Facial, head and shoulder movements that Eyetek reports as events."
        actions={
          <Button variant="outline" asChild>
            <Link to="/gestures/test">
              <Activity aria-hidden />
              Test gestures
            </Link>
          </Button>
        }
      />

      <Card>
        <CardContent className="divide-y">
          <SettingRow
            label="Detect gestures"
            htmlFor="gestures-enabled"
            description="Report trained gestures whenever tracking runs."
            badge={<OverriddenBadge path={["gestures", "enabled"]} />}
          >
            <Switch
              id="gestures-enabled"
              checked={settings?.gestures.enabled ?? false}
              onCheckedChange={(enabled) => update({ gestures: { enabled } })}
              disabled={!settings || saving}
            />
          </SettingRow>
          <SettingRow
            label="Cameras"
            htmlFor="gesture-cameras"
            description="Usually the tracking cameras. All off: the tracking cameras."
            badge={<OverriddenBadge path={["gestures", "cameras"]} />}
          >
            <CameraChecklist
              id="gesture-cameras"
              cameras={cameras}
              selected={gestureCameras.map((c) => c.camera_uid)}
              onChange={(uids) => update({ gestures: { cameras: uids } })}
              disabled={!settings || saving}
            />
          </SettingRow>
          <ModelStatus
            trainedText={
              model
                ? `This camera's gesture model was trained ${formatDate(model.created_ms)} with ${trained.length} gesture${trained.length === 1 ? "" : "s"}.`
                : data && data.recordings.length === 0
                  ? "No gestures recorded for this camera yet. Record the ones you want to use below."
                  : null
            }
            pending={pending}
            training={training}
            progress={job?.total ? Math.round((100 * (job.step ?? 0)) / job.total) : null}
            onTrain={startTraining}
          />
        </CardContent>
      </Card>

      {meta?.gesture_groups.map((group) => (
        <Card key={group.name}>
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
              {groupLabel(group.name)}
              <OverriddenBadge path={["gestures", "gestures"]} />
            </CardTitle>
            <CardDescription>
              {group.source === "pose" ? "Seen by the body tracker." : "Seen by the face tracker."} Only one of
              these is recognized at a time.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="divide-y">
              {meta.gestures
                .filter((g) => g.group === group.name)
                .map((g) => (
                  <GestureRow
                    key={g.name}
                    gesture={g}
                    trained={trained.includes(g.name)}
                    recording={recordings[g.name]}
                    available={available.includes(g.name)}
                    reported={reported.includes(g.name)}
                    onReported={(on) => setReported(g.name, on)}
                    disabled={!settings || saving}
                  />
                ))}
            </ul>
          </CardContent>
        </Card>
      ))}
    </>
  )
}

// What the model was trained on, what's recorded since, and training it
function ModelStatus({
  trainedText,
  pending,
  training,
  progress,
  onTrain,
}: {
  trainedText: string | null
  pending: GestureRecording[]
  training: boolean
  progress: number | null
  onTrain: () => void
}) {
  return (
    <div className="space-y-4 py-4 last:pb-0" aria-live="polite">
      {trainedText && <p className="text-muted-foreground">{trainedText}</p>}
      {training ? (
        <div className="space-y-2">
          <p className="font-medium">Training the gesture model…</p>
          <Progress value={progress ?? 0} aria-label="Training progress" />
        </div>
      ) : (
        pending.length > 0 && (
          <div className="flex flex-col gap-3 rounded-lg border border-primary/30 bg-accent/50 p-4 sm:flex-row sm:items-center">
            <div className="flex-1">
              <p className="font-medium">
                {pending.length} new recording{pending.length === 1 ? "" : "s"} to train
              </p>
              <p className="text-sm text-muted-foreground">
                {pending.map((r) => gestureLabel(r.gesture)).join(", ")}. Train when you've recorded all the
                gestures you want.
              </p>
            </div>
            <Button onClick={onTrain}>Train model</Button>
          </div>
        )
      )}
    </div>
  )
}

function GestureRow({
  gesture,
  trained,
  recording,
  available,
  reported,
  onReported,
  disabled,
}: {
  gesture: GestureMeta
  trained: boolean
  recording: GestureRecording | undefined
  available: boolean
  reported: boolean
  onReported: (on: boolean) => void
  disabled: boolean
}) {
  const id = `report-${gesture.name}`
  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 font-medium">
          {gestureLabel(gesture.name)}
          {gesture.trainable ? (
            recording && !recording.trained ? (
              <Badge variant="outline" className="border-primary/40 text-primary">
                Needs training
              </Badge>
            ) : trained ? (
              <Badge variant="secondary" className="gap-1">
                <Check className="size-3.5" aria-hidden />
                Trained
              </Badge>
            ) : (
              <Badge variant="outline" className="text-muted-foreground">
                Not recorded
              </Badge>
            )
          ) : (
            <Badge variant="outline" className="text-muted-foreground">
              Combined
            </Badge>
          )}
        </p>
        <p className="text-sm text-muted-foreground">
          {gesture.trainable
            ? (gesture.instruction ?? gestureLabel(gesture.name))
            : `Either of ${gesture.components.map(gestureLabel).join(" or ").toLowerCase()}.`}
        </p>
      </div>
      <div className="flex items-center gap-4">
        {available && (
          <label htmlFor={id} className="flex items-center gap-2 text-sm">
            <Switch id={id} checked={reported} onCheckedChange={onReported} disabled={disabled} />
            Report
          </label>
        )}
        {gesture.trainable && (
          <Button variant="outline" asChild>
            <Link to={`/gestures/calibrate/${gesture.name}`}>{trained || recording ? "Record again" : "Record"}</Link>
          </Button>
        )}
        {!gesture.trainable && !available && (
          <span className="flex items-center text-sm text-muted-foreground">
            <Dot aria-hidden />
            Record a part first
          </span>
        )}
      </div>
    </li>
  )
}
