// Gestures: each camera has one gesture model, trained from a recording of
// each gesture (a gesture calibration). Training a gesture retrains the
// camera's model with it included. Combined gestures (e.g. "blink either")
// have no recording of their own: they fire when one of their parts does.

import { Activity, Check, Dot } from "lucide-react"
import { Link } from "react-router"

import { api, type GestureMeta, type Settings } from "@/api/client"
import { CameraSelect } from "@/components/CameraSelect"
import { PageHeader, SettingRow } from "@/components/common"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"
import { findCamera } from "@/lib/cameras"
import { formatDate, gestureAction, gestureLabel, groupLabel } from "@/lib/labels"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"

// Gestures that can be reported given what's trained: trained ones, and
// combined ones with a trained part
export function availableGestures(gestures: GestureMeta[], trained: string[]) {
  return gestures
    .filter((g) => (g.trainable ? trained.includes(g.name) : g.components.some((c) => trained.includes(c))))
    .map((g) => g.name)
}

// The gestures reported: the settings' list, where empty means all available
export function reportedGestures(settings: Settings, available: string[]) {
  const chosen = settings.gestures.gestures
  return chosen.length ? chosen.filter((g) => available.includes(g)) : available
}

export function GesturesPage() {
  const { meta } = useServer()
  const { settings, update, saving } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  const camera =
    settings && cameras
      ? findCamera(settings.gestures.camera ?? settings.tracking.camera, cameras)
      : undefined
  const { data: model } = useData(
    () => (camera ? api.activeModel("gesture", camera.camera_uid) : Promise.resolve(null)),
    [camera?.camera_uid],
  )
  const trained = model?.gestures ?? []
  const available = meta ? availableGestures(meta.gestures, trained) : []
  const reported = settings ? reportedGestures(settings, available) : []

  const setReported = (name: string, on: boolean) => {
    const next = on ? [...reported, name] : reported.filter((g) => g !== name)
    // All of them: store as "all", so newly trained gestures are included
    const all = available.every((g) => next.includes(g))
    update({ gestures: { gestures: all ? [] : next } })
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
          >
            <Switch
              id="gestures-enabled"
              checked={settings?.gestures.enabled ?? false}
              onCheckedChange={(enabled) => update({ gestures: { enabled } })}
              disabled={!settings || saving}
            />
          </SettingRow>
          <SettingRow label="Camera" htmlFor="gesture-camera" description="Usually the tracking camera.">
            <CameraSelect
              id="gesture-camera"
              cameras={cameras}
              value={camera?.camera_uid}
              onChange={(uid) => update({ gestures: { camera: uid } })}
              disabled={!settings || saving}
            />
          </SettingRow>
          <div className="py-4 text-muted-foreground">
            {model
              ? `This camera's gesture model was trained ${formatDate(model.created_ms)} with ${trained.length} gesture${trained.length === 1 ? "" : "s"}.`
              : "No gestures trained for this camera yet. Train the ones you want to use below."}
          </div>
        </CardContent>
      </Card>

      {meta?.gesture_groups.map((group) => (
        <Card key={group.name}>
          <CardHeader>
            <CardTitle className="text-xl">{groupLabel(group.name)}</CardTitle>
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

function GestureRow({
  gesture,
  trained,
  available,
  reported,
  onReported,
  disabled,
}: {
  gesture: GestureMeta
  trained: boolean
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
            trained ? (
              <Badge variant="secondary" className="gap-1">
                <Check className="size-3.5" aria-hidden />
                Trained
              </Badge>
            ) : (
              <Badge variant="outline" className="text-muted-foreground">
                Not trained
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
            ? gestureAction(gesture.name)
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
            <Link to={`/gestures/calibrate/${gesture.name}`}>{trained ? "Retrain" : "Train"}</Link>
          </Button>
        )}
        {!gesture.trainable && !available && (
          <span className="flex items-center text-sm text-muted-foreground">
            <Dot aria-hidden />
            Train a part first
          </span>
        )}
      </div>
    </li>
  )
}
