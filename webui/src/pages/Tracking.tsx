import { Check, Crosshair, Disc, Pencil, Plus, Ruler, Trash2 } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"
import { toast } from "sonner"

import { api, type ModelInfo, type Schemas } from "@/api/client"
import { CameraChecklist } from "@/components/CameraSelect"
import { PageHeader, SettingRow } from "@/components/common"
import { JoystickView } from "@/components/JoystickView"
import { OverriddenBadge, useOverrides } from "@/components/Overrides"
import { SharedBadge } from "@/components/Profiles"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { trackingCameras } from "@/lib/cameras"
import { LEAN_SOURCES, TRACK_MODE_DESCRIPTIONS, formatDate, modelName } from "@/lib/labels"
import { clientName, overriddenValue } from "@/lib/overrides"
import { formatScreenSize } from "@/lib/screen"
import { useServer } from "@/state/server"
import { useData } from "@/state/useData"
import { useSettings } from "@/state/useSettings"

const DEFAULT_SMOOTHING = 2.5 // cm, the server's default
const DEFAULT_DEADZONE = 3 // degrees, the server's default
const DEFAULT_SENSITIVITY = 0.1 // the server's default
// Body assist's offset: cm per unit of the joystick's velocity, growing until
// this many degrees past the dead zone (the server's assist.py)
const ASSIST_REACH = 10
const ASSIST_FULL_LEAN = 6

export function TrackingPage() {
  const { meta } = useServer()
  const { settings, update, saving } = useSettings()
  const { data: cameras } = useData(api.cameras, [])
  const selectedCameras = settings && cameras ? trackingCameras(settings.tracking.cameras, cameras) : []
  const smoothing = settings?.tracking.smoothing ?? DEFAULT_SMOOTHING
  const mode = meta?.track_modes.find((m) => m.id === settings?.tracking.mode)
  const [smoothingDraft, setSmoothingDraft] = useState<number | null>(null)
  const joystick = settings?.tracking.joystick
  const updateJoystick = (patch: Partial<Joystick>) => update({ tracking: { joystick: patch } })

  return (
    <>
      <PageHeader
        title="Tracking"
        description="How your head and eyes move the cursor."
        actions={
          <>
            <Button variant="outline" asChild>
              <Link to="/tracking/test">
                <Crosshair aria-hidden />
                Test
              </Link>
            </Button>
            <Button variant="outline" asChild>
              <Link to="/tracking/record">
                <Disc aria-hidden />
                Record targets
              </Link>
            </Button>
            <Button asChild>
              <Link to="/tracking/calibrate">
                <Plus aria-hidden />
                New calibration
              </Link>
            </Button>
          </>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle className="text-xl">Settings</CardTitle>
        </CardHeader>
        <CardContent className="divide-y">
          <SettingRow
            label="Cameras"
            htmlFor="cameras"
            description="The webcams that watch you. With several, their estimates are combined."
            badge={<OverriddenBadge path={["tracking", "cameras"]} />}
          >
            <CameraChecklist
              id="cameras"
              cameras={cameras}
              selected={selectedCameras.map((c) => c.camera_uid)}
              onChange={(uids) => update({ tracking: { cameras: uids } })}
              disabled={!settings || saving}
              atLeastOne
            />
          </SettingRow>

          <div className="space-y-3 py-4">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-medium" id="mode-label">
                  Mode
                </p>
                <OverriddenBadge path={["tracking", "mode"]} />
              </div>
              <p className="text-sm text-muted-foreground">What moves the cursor.</p>
            </div>
            <RadioGroup
              aria-labelledby="mode-label"
              value={settings?.tracking.mode}
              onValueChange={(mode) => update({ tracking: { mode } })}
              disabled={!settings || saving}
              className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4"
            >
              {meta?.track_modes.map((mode) => (
                <Label
                  key={mode.id}
                  htmlFor={`mode-${mode.id}`}
                  className="flex cursor-pointer items-start gap-3 rounded-lg border p-4 font-normal has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-accent"
                >
                  <RadioGroupItem
                    id={`mode-${mode.id}`}
                    value={mode.id}
                    className="mt-0.5"
                    aria-labelledby={`mode-${mode.id}-label`}
                    aria-describedby={`mode-${mode.id}-text`}
                  />
                  <span className="space-y-1">
                    <span id={`mode-${mode.id}-label`} className="block font-medium">
                      {mode.label}
                    </span>
                    <span id={`mode-${mode.id}-text`} className="block text-sm text-muted-foreground">
                      {TRACK_MODE_DESCRIPTIONS[mode.id]}
                    </span>
                  </span>
                </Label>
              ))}
            </RadioGroup>
          </div>

          <SettingRow
            label="Steadiness"
            htmlFor="smoothing"
            description="Damps cursor movements smaller than this many centimeters on the screen, such as jitter; larger ones pass through. Higher holds the cursor stiller, but makes small, deliberate moves sluggish."
            badge={<OverriddenBadge path={["tracking", "smoothing"]} />}
          >
            <div className="flex items-center gap-4">
              <Slider
                id="smoothing"
                min={0}
                max={5}
                step={0.5}
                value={[smoothingDraft ?? smoothing]}
                onValueChange={([v]) => setSmoothingDraft(v)}
                onValueCommit={([v]) => {
                  setSmoothingDraft(null)
                  update({ tracking: { smoothing: v } })
                }}
                disabled={!settings || saving}
                aria-label="Steadiness"
              />
              <span className="w-16 shrink-0 whitespace-nowrap text-right tabular-nums text-muted-foreground">
                {(smoothingDraft ?? smoothing) === 0 ? "Off" : `${(smoothingDraft ?? smoothing).toFixed(1)} cm`}
              </span>
            </div>
          </SettingRow>

          <SettingRow
            label="Screen size"
            description="Turns positions in centimeters into pixels. Until it's set, 96 pixels per inch is assumed."
            badge={<SharedBadge />}
          >
            <div className="flex items-center justify-between gap-4">
              <span className={settings?.screen.size_mm ? "" : "text-muted-foreground"}>
                {settings?.screen.size_mm ? formatScreenSize(settings.screen.size_mm) : "Not set"}
              </span>
              <Button variant="outline" asChild>
                <Link to="/tracking/screen">
                  <Ruler aria-hidden />
                  Set
                </Link>
              </Button>
            </div>
          </SettingRow>
        </CardContent>
      </Card>

      {/* The body joystick drives the cursor in the Body mode, and offsets
          it with Body assist in the others */}
      {mode && joystick && mode.joystick && (
        <Card>
          <CardHeader>
            <CardTitle className="text-xl">Body joystick</CardTitle>
            <CardDescription>How leaning moves the cursor.</CardDescription>
          </CardHeader>
          <CardContent className="divide-y">
            <JoystickSettings joystick={joystick} onChange={updateJoystick} disabled={!settings || saving} />
          </CardContent>
        </Card>
      )}
      {mode && joystick && mode.weights !== null && (
        <Card>
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
              <label htmlFor="body-assist">Body assist</label>
              <Badge variant="outline" className="font-normal">
                Experimental
              </Badge>
              <OverriddenBadge path={["tracking", "joystick", "assist"]} />
            </CardTitle>
            <CardDescription>
              Lean to shift the cursor from where your head and eyes put it, onto the exact spot. Sit back up, and
              it's where they put it again.
            </CardDescription>
            <CardAction>
              <Switch
                id="body-assist"
                checked={joystick.assist}
                onCheckedChange={(assist) => update({ tracking: { joystick: { assist } } })}
                disabled={!settings || saving}
              />
            </CardAction>
          </CardHeader>
          {joystick.assist && (
            <CardContent className="divide-y">
              <JoystickSettings joystick={joystick} onChange={updateJoystick} disabled={!settings || saving} assist />
            </CardContent>
          )}
        </Card>
      )}

      {settings &&
        selectedCameras.map((camera) => (
          <Calibrations
            key={camera.camera_uid}
            cameraUid={camera.camera_uid}
            cameraName={camera.name}
            chosen={settings.tracking.calibrations[camera.camera_uid]}
            onUse={(id) => update({ tracking: { calibrations: { [camera.camera_uid]: id } } })}
          />
        ))}
    </>
  )
}

type Joystick = Schemas["JoystickSettings"]

// Body assist (`assist`) shifts the cursor by the lean, rather than moving it
function JoystickSettings({
  joystick,
  onChange,
  disabled,
  assist = false,
}: {
  joystick: Joystick
  onChange: (patch: Partial<Joystick>) => void
  disabled: boolean
  assist?: boolean
}) {
  const [deadzoneDraft, setDeadzoneDraft] = useState<number | null>(null)
  const [sensitivityDraft, setSensitivityDraft] = useState<number | null>(null)
  const deadzone = deadzoneDraft ?? joystick.deadzone ?? DEFAULT_DEADZONE
  const sensitivity = sensitivityDraft ?? joystick.sensitivity ?? DEFAULT_SENSITIVITY

  return (
    <>
      <SettingRow
        label="Dead zone"
        htmlFor="joystick-deadzone"
        description={`How far you can lean from how you usually sit before the cursor ${assist ? "shifts" : "moves"}. Wider ignores more of your everyday movement.`}
        badge={<OverriddenBadge path={["tracking", "joystick", "deadzone"]} />}
      >
        <div className="flex items-center gap-4">
          <Slider
            id="joystick-deadzone"
            min={0}
            max={10}
            step={0.5}
            value={[deadzone]}
            onValueChange={([v]) => setDeadzoneDraft(v)}
            onValueCommit={([v]) => {
              setDeadzoneDraft(null)
              onChange({ deadzone: v })
            }}
            disabled={disabled}
            aria-label="Dead zone"
          />
          <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">{deadzone.toFixed(1)}°</span>
        </div>
      </SettingRow>

      <SettingRow
        label="Sensitivity"
        htmlFor="joystick-sensitivity"
        description={
          assist
            ? `How far the cursor shifts for each degree you lean past the dead zone: ${(ASSIST_REACH * sensitivity).toFixed(1)} cm, up to ${(ASSIST_REACH * sensitivity * ASSIST_FULL_LEAN).toFixed(1)} cm.`
            : "How much faster the cursor moves for each degree you lean past the dead zone."
        }
        badge={<OverriddenBadge path={["tracking", "joystick", "sensitivity"]} />}
      >
        <div className="flex items-center gap-4">
          <Slider
            id="joystick-sensitivity"
            min={0.02}
            max={0.4}
            step={0.01}
            value={[sensitivity]}
            onValueChange={([v]) => setSensitivityDraft(v)}
            onValueCommit={([v]) => {
              setSensitivityDraft(null)
              onChange({ sensitivity: v })
            }}
            disabled={disabled}
            aria-label="Sensitivity"
          />
          <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">{sensitivity.toFixed(2)}</span>
        </div>
      </SettingRow>

      <SettingRow
        label="Lean measured from"
        htmlFor="joystick-landmarks"
        description="Head pose: where your head pivots on your neck, so turning or nodding your head hardly counts. The others follow body landmarks."
        badge={<OverriddenBadge path={["tracking", "joystick", "landmarks"]} />}
      >
        <Select
          value={joystick.landmarks}
          onValueChange={(landmarks) => onChange({ landmarks: landmarks as Joystick["landmarks"] })}
          disabled={disabled}
        >
          <SelectTrigger id="joystick-landmarks" className="w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(LEAN_SOURCES).map(([id, label]) => (
              <SelectItem key={id} value={id}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </SettingRow>

      <SettingRow
        label="Your lean"
        description={`Inside the circle, the dead zone, leaning doesn't ${assist ? "shift" : "move"} the cursor. Changing these settings restarts tracking for a moment, and it learns your resting posture again.`}
      >
        <JoystickView deadzone={deadzone} />
      </SettingRow>
    </>
  )
}

function Calibrations({
  cameraUid,
  cameraName,
  chosen,
  onUse,
}: {
  cameraUid: string
  cameraName: string
  chosen: string | undefined
  onUse: (id: string) => void
}) {
  // This camera's calibrations, plus older ones that don't record a camera
  const { data: models, reload } = useData(() => api.models("tracking"), [])
  const { data: active, reload: reloadActive } = useData(
    () => api.activeModel("tracking", cameraUid),
    [cameraUid, chosen],
  )
  const mine = (models ?? [])
    .filter((m) => m.camera_uid === cameraUid || m.camera_uid === null)
    .reverse() // newest first
  // The calibration an app's overrides use instead, while it runs
  const { overrides, client } = useOverrides()
  const overriding = overriddenValue(overrides, ["tracking", "calibrations", cameraUid])

  const refresh = () => {
    reload()
    reloadActive()
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-xl">
          Calibrations
          <OverriddenBadge path={["tracking", "calibrations", cameraUid]} />
        </CardTitle>
        <CardDescription>
          For {cameraName}. The active one is used whenever tracking runs on this camera.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {models && mine.length === 0 ? (
          <div className="rounded-lg border border-dashed p-8 text-center">
            <p className="font-medium">Not calibrated yet</p>
            <p className="mb-4 text-muted-foreground">
              Without a calibration, tracking uses a generic model and is much less accurate.
            </p>
            <Button asChild>
              <Link to="/tracking/calibrate">Calibrate this camera</Link>
            </Button>
          </div>
        ) : (
          <ul className="divide-y">
            {mine.map((model) => (
              <CalibrationRow
                key={model.id}
                model={model}
                active={model.id === active?.id}
                inUseBy={model.id === overriding && model.id !== active?.id ? clientName(client) : null}
                onUse={() => onUse(model.id)}
                onChanged={refresh}
              />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function CalibrationRow({
  model,
  active,
  inUseBy,
  onUse,
  onChanged,
}: {
  model: ModelInfo
  active: boolean
  inUseBy: string | null // the app whose overrides use it instead
  onUse: () => void
  onChanged: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [label, setLabel] = useState(model.label ?? "")
  const { profiles } = useServer()
  const shared = (profiles?.length ?? 0) > 1

  const save = async () => {
    try {
      await api.labelModel("tracking", model.id, label.trim() || null)
      setEditing(false)
      onChanged()
    } catch (e) {
      toast.error("Couldn't rename it", { description: (e as Error).message })
    }
  }

  const remove = async () => {
    try {
      await api.deleteModel("tracking", model.id)
      onChanged()
    } catch (e) {
      toast.error("Couldn't delete it", { description: (e as Error).message })
    }
  }

  return (
    <li className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        {editing ? (
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              save()
            }}
          >
            <Input
              autoFocus
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder={formatDate(model.created_ms)}
              aria-label="Name"
            />
            <Button type="submit">Save</Button>
            <Button type="button" variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </form>
        ) : (
          <>
            <p className="flex flex-wrap items-center gap-2 font-medium">
              {modelName(model)}
              {active && (
                <Badge className="gap-1">
                  <Check className="size-3.5" aria-hidden />
                  Active
                </Badge>
              )}
              {inUseBy && (
                <Badge variant="outline" className="border-warning/60 bg-warning/10 font-normal text-foreground">
                  In use by {inUseBy}
                </Badge>
              )}
            </p>
            <p className="text-sm text-muted-foreground">
              {model.label && `${formatDate(model.created_ms)} · `}
              {model.loss !== null && model.loss !== undefined && `Fit error ${model.loss.toFixed(2)} cm`}
              {model.camera_uid === null && " · camera not recorded"}
            </p>
          </>
        )}
      </div>
      {!editing && (
        <div className="flex gap-2">
          {!active && (
            <Button variant="outline" onClick={onUse}>
              Use
            </Button>
          )}
          <Button variant="ghost" size="icon" aria-label="Rename" onClick={() => setEditing(true)}>
            <Pencil aria-hidden />
          </Button>
          <AlertDialog>
            <AlertDialogTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Delete">
                <Trash2 aria-hidden />
              </Button>
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete this calibration?</AlertDialogTitle>
                <AlertDialogDescription>
                  {modelName(model)} will be deleted{shared && ", for every profile"}. This can't be undone.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep it</AlertDialogCancel>
                <AlertDialogAction onClick={remove}>Delete</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      )}
    </li>
  )
}
