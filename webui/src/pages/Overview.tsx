import { Crosshair, Hand, MousePointer2, Play, Square, Target, TriangleAlert, X } from "lucide-react"
import { Link } from "react-router"
import { toast } from "sonner"

import { api } from "@/api/client"
import { ErrorAlert, PageHeader, StateBadge } from "@/components/common"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { gestureLabel } from "@/lib/labels"
import { useAction } from "@/state/useAction"
import { useServer } from "@/state/server"
import { useGestureModel } from "@/state/useGestureModel"
import { useGestureTraining } from "@/state/useGestureTraining"

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  )
}

// Gestures recorded since the camera's model was last trained: they aren't
// recognized until it's trained again
function UntrainedGestures() {
  const { camera, data, reload } = useGestureModel()
  const { training, train } = useGestureTraining(camera?.camera_uid, (done) => {
    reload()
    if (done.state === "succeeded") toast.success("Gesture model trained")
    else if (done.state === "failed") toast.error("Training failed", { description: done.error ?? undefined })
  })
  const pending = (data?.recordings ?? []).filter((r) => !r.trained)
  if (!pending.length || training) return null // training shows under Activity

  return (
    <Alert className="border-warning/50 bg-warning/5 has-[>svg]:grid-cols-[calc(var(--spacing)*5)_1fr]">
      <TriangleAlert className="size-5! text-warning!" aria-hidden />
      <AlertTitle className="text-base">
        {pending.length} gesture recording{pending.length === 1 ? " isn't" : "s aren't"} trained yet
      </AlertTitle>
      <AlertDescription className="space-y-3 text-base">
        <p>
          {pending.map((r) => gestureLabel(r.gesture)).join(", ")}: not recognized until the gesture model is
          trained.
        </p>
        <div className="flex flex-wrap gap-3">
          <Button
            onClick={() => train().catch((e: Error) => toast.error("Couldn't start training", { description: e.message }))}
          >
            Train model
          </Button>
          <Button variant="outline" asChild>
            <Link to="/gestures">Review gestures</Link>
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  )
}

export function OverviewPage() {
  const { status, jobs, meta } = useServer()
  const { pending, run } = useAction()
  const pipeline = status?.pipeline
  const active = pipeline?.state === "running" || pipeline?.state === "starting"
  const trackingNames = pipeline?.cameras
    .filter((c) => pipeline.tracking_cameras.includes(c.camera_uid))
    .map((c) => c.name)
  const calibrated = pipeline ? Object.values(pipeline.models).filter((m) => m !== "base").length : 0
  const models = pipeline ? Object.keys(pipeline.models).length : 0
  const runningJobs = Object.values(jobs).filter((j) => j.state === "running")

  return (
    <>
      <PageHeader title="Overview" description="Eyetek tracks your head, eyes and gestures through a webcam." />

      {status?.session && (
        <Alert>
          <Target aria-hidden />
          <AlertTitle>Busy with {status.session.owner}</AlertTitle>
          <AlertDescription>Other changes wait until it's done.</AlertDescription>
        </Alert>
      )}

      <UntrainedGestures />

      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-4">
          <div className="space-y-1.5">
            <CardTitle className="text-xl">Tracking</CardTitle>
            <CardDescription>The camera, calibration and gestures in use right now.</CardDescription>
          </div>
          {pipeline ? <StateBadge state={pipeline.state} /> : <Skeleton className="h-8 w-24" />}
        </CardHeader>
        <CardContent className="space-y-6">
          {pipeline?.state === "error" && pipeline.error && (
            <ErrorAlert title="Tracking stopped" message={pipeline.error} />
          )}
          {active && pipeline ? (
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Detail label={trackingNames && trackingNames.length > 1 ? "Cameras" : "Camera"}>
                {trackingNames?.join(", ") || "—"}
              </Detail>
              <Detail label="Calibration">
                {calibrated === 0 ? (
                  <span className="text-warning">None (base model)</span>
                ) : calibrated === models ? (
                  "Calibrated"
                ) : (
                  <span className="text-warning">
                    {calibrated} of {models} cameras
                  </span>
                )}
              </Detail>
              <Detail label="Mode">
                {pipeline.config?.tracking?.weights
                  ? "Custom"
                  : (meta?.track_modes.find((m) => m.id === pipeline.config?.tracking?.mode)?.label ?? "—")}
              </Detail>
              <Detail label="Gestures">
                {pipeline.gesture_model_ids.length
                  ? pipeline.gestures.length
                    ? `${pipeline.gestures.length} enabled`
                    : "All trained"
                  : "Off"}
              </Detail>
            </dl>
          ) : (
            pipeline && (
              <p className="text-muted-foreground">
                Tracking is stopped. Start it with your saved settings, or set it up first.
              </p>
            )
          )}
          <div className="flex flex-wrap gap-3">
            {active ? (
              <Button variant="outline" disabled={pending} onClick={() => run(api.stop, "Couldn't stop tracking")}>
                <Square aria-hidden />
                Stop tracking
              </Button>
            ) : (
              <Button disabled={pending || !pipeline} onClick={() => run(api.start, "Couldn't start tracking")}>
                <Play aria-hidden />
                Start tracking
              </Button>
            )}
            <Button variant="outline" asChild>
              <Link to="/tracking/test">
                <Crosshair aria-hidden />
                Test tracking
              </Link>
            </Button>
          </div>
        </CardContent>
      </Card>

      {(runningJobs.length > 0 || status?.recording) && (
        <Card>
          <CardHeader>
            <CardTitle className="text-xl">Activity</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {status?.recording && (
              <p className="flex items-center gap-2">
                <span className="size-2.5 animate-pulse rounded-full bg-destructive" aria-hidden />
                Recording to <code className="text-sm">{status.recording.path}</code>
              </p>
            )}
            {runningJobs.map((job) => (
              <div key={job.id} className="flex items-center gap-4">
                <div className="min-w-0 flex-1 space-y-2">
                  <p className="font-medium">
                    {job.kind === "finetune" ? "Training a tracking calibration" : "Training gestures"}
                  </p>
                  <Progress
                    value={job.total ? (100 * (job.step ?? 0)) / job.total : 0}
                    aria-label="Training progress"
                  />
                </div>
                <Button variant="ghost" size="icon" aria-label="Cancel" onClick={() => run(() => api.cancelJob(job.id))}>
                  <X aria-hidden />
                </Button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <Crosshair className="size-5 text-primary" aria-hidden />
              Tracking
            </CardTitle>
            <CardDescription>
              Choose the camera and how the cursor moves. Calibrate once per camera and seat.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button asChild>
              <Link to="/tracking/calibrate">Calibrate</Link>
            </Button>
            <Button variant="outline" asChild>
              <Link to="/tracking">Settings</Link>
            </Button>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <Hand className="size-5 text-primary" aria-hidden />
              Gestures
            </CardTitle>
            <CardDescription>
              Blinks, smiles, head and shoulder movements. Record the ones you want, train once, then turn them on.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button variant="outline" asChild>
              <Link to="/gestures">Set up gestures</Link>
            </Button>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-lg">
              <MousePointer2 className="size-5 text-primary" aria-hidden />
              Mouse
            </CardTitle>
            <CardDescription>
              Settings for Eyetek Mouse, the desktop app that moves the pointer where you point and clicks with
              gestures. The app isn't included in this version yet.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Button variant="outline" asChild>
              <Link to="/mouse">Set up the mouse</Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    </>
  )
}
