// Eyetek Mouse's settings: the desktop app that moves the system's pointer
// where the user points and clicks with gestures. The app isn't part of this
// version yet; its settings live here, per profile, ready for when it is.
// They aren't pipeline settings, so nothing here changes what tracking runs.

import { RotateCcw, Ruler, TriangleAlert } from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"
import { Link } from "react-router"

import type { Meta, Settings } from "@/api/client"
import { PageHeader, SettingRow } from "@/components/common"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { groupedGestures, reportedGestures } from "@/lib/gestures"
import { MOUSE_FOLLOW, MOUSE_TARGETING, MOUSE_ZOOM, gestureLabel } from "@/lib/labels"
import {
  bindingHint,
  boundGestures,
  formatMagnification,
  formatPercent,
  formatSeconds,
  combinedParts,
  listGestures,
  previewDiameter,
  unseenBindings,
  withReported,
  type MouseSettings,
} from "@/lib/mouse"
import { formatScreenSize, pxPerCm } from "@/lib/screen"
import { useServer } from "@/state/server"
import { useGestureModel } from "@/state/useGestureModel"
import { useSettings } from "@/state/useSettings"

const NONE = "__none" // the binding menus' "None" entry (Radix rejects "")
const PREVIEW_MAX_PX = 160 // the widest circle the cursor preview shows

type Update = (patch: Record<string, unknown>) => void

export function MousePage() {
  const { meta } = useServer()
  const { settings, update, saving } = useSettings()
  // The defaults stand in until the settings arrive, disabled
  const mouse = settings?.mouse ?? meta?.mouse.defaults
  const disabled = !settings || saving

  return (
    <>
      <PageHeader
        title="Mouse"
        description="Settings for Eyetek Mouse, the desktop app that moves the pointer where you point and clicks with gestures. Turn Eyetek Mouse on or off from the tray icon. Without the Eyetek app, start it on the computer whose pointer it moves: eyetek mouse."
        actions={
          <Button
            variant="outline"
            disabled={!settings || !meta || saving}
            onClick={() => meta && update({ mouse: meta.mouse.defaults })}
          >
            <RotateCcw aria-hidden />
            Reset to defaults
          </Button>
        }
      />

      {meta && mouse && (
        <>
          <BindingsCard meta={meta} mouse={mouse} settings={settings} update={update} disabled={disabled} />
          <CursorCard mouse={mouse} settings={settings} update={update} disabled={disabled} />
          <ClickingCard mouse={mouse} update={update} disabled={disabled} />
          <DwellCard mouse={mouse} update={update} disabled={disabled} />
          <ScreenCard mouse={mouse} settings={settings} update={update} disabled={disabled} />
        </>
      )}
    </>
  )
}

// Which gesture triggers each action, and whether the mouse will get them
function BindingsCard({
  meta,
  mouse,
  settings,
  update,
  disabled,
}: {
  meta: Meta
  mouse: MouseSettings
  settings: Settings | null
  update: Update
  disabled: boolean
}) {
  const { data, available } = useGestureModel()
  const known = data !== undefined // the trained gestures are loaded
  const groups = groupedGestures(meta.gestures, meta.gesture_groups)
  const components = combinedParts(meta.gestures)
  const actions = meta.mouse.actions
  const bound = boundGestures(mouse.bindings, actions)
  const reported = settings ? reportedGestures(settings, available) : []
  const unseen = known && settings ? unseenBindings(bound, available, reported) : null
  const untrained = unseen?.untrained ?? []
  const unreported = unseen?.unreported ?? []

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Gestures</CardTitle>
        <CardDescription>Which gesture triggers each action. A gesture triggers only one action.</CardDescription>
      </CardHeader>
      <CardContent className="divide-y">
        {/* First: without them, none of the rows below does anything */}
        {settings && (
          <Notices
            settings={settings}
            untrained={untrained}
            unreported={unreported}
            reported={reported}
            available={available}
            update={update}
            disabled={disabled}
          />
        )}
        {actions.map((action) => (
          <SettingRow
            key={action.id}
            label={action.label}
            htmlFor={`bind-${action.id}`}
            description={action.description}
          >
            <Select
              value={mouse.bindings[action.id] ?? NONE}
              onValueChange={(value) =>
                update({ mouse: { bindings: { [action.id]: value === NONE ? null : value } } })
              }
              disabled={disabled}
            >
              <SelectTrigger id={`bind-${action.id}`} className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NONE}>None</SelectItem>
                {groups.map((group) => (
                  <SelectGroup key={group.name}>
                    <SelectLabel>{group.label}</SelectLabel>
                    {group.gestures.map((g) => {
                      const trained = known ? available : null
                      const hint = bindingHint(g.name, action.id, mouse.bindings, actions, trained, components)
                      return (
                        <SelectItem key={g.name} value={g.name} disabled={hint?.disabled}>
                          {gestureLabel(g.name)}
                          {hint && <span className="text-sm text-muted-foreground">{hint.text}</span>}
                        </SelectItem>
                      )
                    })}
                  </SelectGroup>
                ))}
              </SelectContent>
            </Select>
          </SettingRow>
        ))}
      </CardContent>
    </Card>
  )
}

// Why the mouse wouldn't get the bound gestures, and what to do about it
function Notices({
  settings,
  untrained,
  unreported,
  reported,
  available,
  update,
  disabled,
}: {
  settings: Settings
  untrained: string[]
  unreported: string[]
  reported: string[]
  available: string[]
  update: Update
  disabled: boolean
}) {
  const notices: ReactNode[] = []
  if (!settings.gestures.enabled) {
    notices.push(
      <Notice key="off" title="Gestures are off" text="Gestures are off for this profile, so the mouse can't see them.">
        <Button onClick={() => update({ gestures: { enabled: true } })} disabled={disabled}>
          Turn on gestures
        </Button>
      </Notice>,
    )
  }
  if (unreported.length) {
    const them = unreported.length === 1 ? "it" : "them"
    notices.push(
      <Notice
        key="unreported"
        title={`${listGestures(unreported)} ${unreported.length === 1 ? "isn't" : "aren't"} reported`}
        text="Only the gestures this profile reports reach the mouse."
      >
        <Button
          onClick={() => update({ gestures: { gestures: withReported(reported, unreported, available) } })}
          disabled={disabled}
        >
          Report {them}
        </Button>
      </Notice>,
    )
  }
  if (untrained.length) {
    const them = untrained.length === 1 ? "it" : "them"
    notices.push(
      <Notice
        key="untrained"
        title={`${listGestures(untrained)} ${untrained.length === 1 ? "isn't" : "aren't"} trained`}
        text="The mouse can't see a gesture until it's recorded and the gesture model is trained."
      >
        <Button variant="outline" asChild>
          <Link to="/gestures">Record {them} on the Gestures page</Link>
        </Button>
      </Notice>,
    )
  }
  if (!notices.length) return null
  return <div className="space-y-3 pb-4">{notices}</div>
}

function Notice({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <Alert className="border-warning/50 bg-warning/5 has-[>svg]:grid-cols-[calc(var(--spacing)*5)_1fr]">
      <TriangleAlert className="size-5! text-warning!" aria-hidden />
      <AlertTitle className="line-clamp-none text-base">{title}</AlertTitle>
      <AlertDescription className="space-y-3 text-base">
        <p>{text}</p>
        <div className="flex flex-wrap gap-3">{children}</div>
      </AlertDescription>
    </Alert>
  )
}

// The circle the mouse draws, with a preview at its size on this screen
function CursorCard({
  mouse,
  settings,
  update,
  disabled,
}: {
  mouse: MouseSettings
  settings: Settings | null
  update: Update
  disabled: boolean
}) {
  const { cursor } = mouse
  const [diameterDraft, setDiameterDraft] = useState<number | null>(null)
  const [opacityDraft, setOpacityDraft] = useState<number | null>(null)
  const [colorDraft, setColorDraft] = useState<string | null>(null)
  const diameter = diameterDraft ?? cursor.diameter_mm
  const opacity = opacityDraft ?? cursor.opacity
  const color = colorDraft ?? cursor.color
  const updateCursor = (patch: Partial<MouseSettings["cursor"]>) =>
    update({ mouse: { cursor: patch } })

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Cursor</CardTitle>
        <CardDescription>The circle Eyetek Mouse draws where you point. A click lands within it.</CardDescription>
      </CardHeader>
      <CardContent className="divide-y">
        <CursorPreview
          diameterMm={diameter}
          opacity={opacity}
          color={color}
          crosshair={cursor.crosshair}
          settings={settings}
        />
        <SettingRow
          label="Diameter"
          htmlFor="cursor-diameter"
          description="On the screen. Wider forgives more wobble, but holds more controls to choose from."
        >
          <div className="flex items-center gap-4">
            <Slider
              id="cursor-diameter"
              min={5}
              max={100}
              step={1}
              value={[diameter]}
              onValueChange={([v]) => setDiameterDraft(v)}
              onValueCommit={([v]) => {
                setDiameterDraft(null)
                updateCursor({ diameter_mm: v })
              }}
              disabled={disabled}
              aria-label="Diameter"
            />
            <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">{diameter} mm</span>
          </div>
        </SettingRow>
        <SettingRow label="Opacity" htmlFor="cursor-opacity" description="How much the circle hides what's under it.">
          <div className="flex items-center gap-4">
            <Slider
              id="cursor-opacity"
              min={0}
              max={1}
              step={0.05}
              value={[opacity]}
              onValueChange={([v]) => setOpacityDraft(v)}
              onValueCommit={([v]) => {
                setOpacityDraft(null)
                updateCursor({ opacity: v })
              }}
              disabled={disabled}
              aria-label="Opacity"
            />
            <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">
              {formatPercent(opacity)}
            </span>
          </div>
        </SettingRow>
        <SettingRow label="Color" htmlFor="cursor-color" description="The circle's and the crosshair's.">
          <ColorInput
            id="cursor-color"
            value={color}
            onChange={setColorDraft}
            onCommit={(c) => {
              setColorDraft(null)
              updateCursor({ color: c })
            }}
            disabled={disabled}
          />
        </SettingRow>
        <SettingRow
          label="Crosshair"
          htmlFor="cursor-crosshair"
          description="A small cross at the circle's center: where an exact click lands."
        >
          <Switch
            id="cursor-crosshair"
            checked={cursor.crosshair}
            onCheckedChange={(crosshair) => updateCursor({ crosshair })}
            disabled={disabled}
          />
        </SettingRow>
      </CardContent>
    </Card>
  )
}

function CursorPreview({
  diameterMm,
  opacity,
  color,
  crosshair,
  settings,
}: {
  diameterMm: number
  opacity: number
  color: string
  crosshair: boolean
  settings: Settings | null
}) {
  const { px, scale } = previewDiameter(diameterMm, pxPerCm(settings), PREVIEW_MAX_PX)
  const arm = Math.min(12, px / 2) // the crosshair's length
  return (
    <div className="space-y-2 pb-4">
      <div
        role="img"
        aria-label={`The cursor: a circle ${diameterMm} mm across${crosshair ? " with a crosshair" : ""}`}
        className="flex items-center justify-center rounded-lg border bg-muted/40"
        style={{ height: PREVIEW_MAX_PX + 32 }}
      >
        <div className="relative shrink-0 rounded-full border" style={{ width: px, height: px, borderColor: color }}>
          <div className="absolute inset-0 rounded-full" style={{ backgroundColor: color, opacity }} />
          {crosshair && (
            <>
              <div
                className="absolute left-1/2 top-1/2 h-px -translate-x-1/2 -translate-y-1/2"
                style={{ width: arm, backgroundColor: color }}
              />
              <div
                className="absolute left-1/2 top-1/2 w-px -translate-x-1/2 -translate-y-1/2"
                style={{ height: arm, backgroundColor: color }}
              />
            </>
          )}
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        {scale < 1
          ? `Shown at ${Math.round(scale * 100)}% of its size on this screen, to fit.`
          : "Shown at its size on this screen."}
      </p>
    </div>
  )
}

// A color picker: onChange with each color tried (so the preview follows),
// onCommit when the picker is done (the native "change" event, which React's
// onChange doesn't tell apart from the trying)
function ColorInput({
  id,
  value,
  onChange,
  onCommit,
  disabled,
}: {
  id: string
  value: string
  onChange: (color: string) => void
  onCommit: (color: string) => void
  disabled: boolean
}) {
  const ref = useRef<HTMLInputElement>(null)
  const commit = useRef(onCommit)
  useEffect(() => {
    commit.current = onCommit
  })
  useEffect(() => {
    const input = ref.current
    if (!input) return
    const onNativeChange = () => commit.current(input.value)
    input.addEventListener("change", onNativeChange)
    return () => input.removeEventListener("change", onNativeChange)
  }, [])
  return (
    <Input
      ref={ref}
      id={id}
      type="color"
      className="h-11 w-20 p-1"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
    />
  )
}

// How the pointer follows the circle and where clicks land
function ClickingCard({
  mouse,
  update,
  disabled,
}: {
  mouse: MouseSettings
  update: Update
  disabled: boolean
}) {
  const { targeting } = mouse
  const [magnificationDraft, setMagnificationDraft] = useState<number | null>(null)
  const [lostDraft, setLostDraft] = useState<number | null>(null)
  const magnification = magnificationDraft ?? targeting.magnification
  const lostSeconds = lostDraft ?? mouse.lost_after_ms / 1000
  const updateTargeting = (patch: Partial<MouseSettings["targeting"]>) =>
    update({ mouse: { targeting: patch } })

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Clicking</CardTitle>
        <CardDescription>How the pointer moves, and where a click lands.</CardDescription>
      </CardHeader>
      <CardContent className="divide-y">
        <RadioCards
          id="follow"
          label="Pointer follows"
          description="When the system's pointer moves to the circle."
          value={mouse.follow}
          choices={MOUSE_FOLLOW}
          onChange={(follow) => update({ mouse: { follow } })}
          disabled={disabled}
        />
        <RadioCards
          id="targeting"
          label="Click lands"
          description="Where in the circle a click goes."
          value={targeting.mode}
          choices={MOUSE_TARGETING}
          onChange={(mode) => updateTargeting({ mode })}
          disabled={disabled}
        />
        <SettingRow
          label="Zoom"
          htmlFor="zoom"
          description="Before a click, magnifies what's around the circle: point at what you want in it, and make the click gesture again. When unsure: when two controls are about as near."
        >
          <Select
            value={targeting.zoom}
            onValueChange={(zoom) => updateTargeting({ zoom: zoom as MouseSettings["targeting"]["zoom"] })}
            disabled={disabled}
          >
            <SelectTrigger id="zoom" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(MOUSE_ZOOM).map(([id, label]) => (
                <SelectItem key={id} value={id}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </SettingRow>
        {targeting.zoom !== "never" && (
          <SettingRow label="Magnification" htmlFor="magnification" description="How much the zoom magnifies.">
            <div className="flex items-center gap-4">
              <Slider
                id="magnification"
                min={1.5}
                max={8}
                step={0.5}
                value={[magnification]}
                onValueChange={([v]) => setMagnificationDraft(v)}
                onValueCommit={([v]) => {
                  setMagnificationDraft(null)
                  updateTargeting({ magnification: v })
                }}
                disabled={disabled}
                aria-label="Magnification"
              />
              <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">
                {formatMagnification(magnification)}
              </span>
            </div>
          </SettingRow>
        )}
        <SettingRow
          label="Lost after"
          htmlFor="lost-after"
          description="Without a position for this long, the circle shows that your face is lost and clicks are ignored."
        >
          <div className="flex items-center gap-4">
            <Slider
              id="lost-after"
              min={0.2}
              max={5}
              step={0.1}
              value={[lostSeconds]}
              onValueChange={([v]) => setLostDraft(v)}
              onValueCommit={([v]) => {
                setLostDraft(null)
                update({ mouse: { lost_after_ms: Math.round(v * 1000) } })
              }}
              disabled={disabled}
              aria-label="Lost after"
            />
            <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">
              {formatSeconds(Math.round(lostSeconds * 1000))}
            </span>
          </div>
        </SettingRow>
      </CardContent>
    </Card>
  )
}

// A small enumeration as cards, one per choice
// Clicking by holding the circle still, besides gestures
function DwellCard({ mouse, update, disabled }: { mouse: MouseSettings; update: Update; disabled: boolean }) {
  const { dwell } = mouse
  const [timeDraft, setTimeDraft] = useState<number | null>(null)
  const seconds = timeDraft ?? dwell.time_ms / 1000
  const updateDwell = (patch: Partial<MouseSettings["dwell"]>) => update({ mouse: { dwell: patch } })

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Dwell clicking</CardTitle>
        <CardDescription>
          Clicks where the circle stays still a moment, as well as with gestures: for when gestures are tiring, or
          aren't trained yet.
        </CardDescription>
      </CardHeader>
      <CardContent className="divide-y">
        <SettingRow
          label="Dwell click"
          htmlFor="dwell-enabled"
          description="Hold the circle still to click there. Look elsewhere before the next click."
        >
          <Switch
            id="dwell-enabled"
            checked={dwell.enabled}
            onCheckedChange={(enabled) => updateDwell({ enabled })}
            disabled={disabled}
          />
        </SettingRow>
        {dwell.enabled && (
          <>
            <SettingRow
              label="Hold still for"
              htmlFor="dwell-time"
              description="How long the circle stays still before it clicks. A ring around it fills meanwhile."
            >
              <div className="flex items-center gap-4">
                <Slider
                  id="dwell-time"
                  min={0.3}
                  max={3}
                  step={0.1}
                  value={[seconds]}
                  onValueChange={([v]) => setTimeDraft(v)}
                  onValueCommit={([v]) => {
                    setTimeDraft(null)
                    updateDwell({ time_ms: Math.round(v * 1000) })
                  }}
                  disabled={disabled}
                  aria-label="Hold still for"
                />
                <span className="w-16 shrink-0 text-right tabular-nums text-muted-foreground">
                  {formatSeconds(Math.round(seconds * 1000))}
                </span>
              </div>
            </SettingRow>
            <SettingRow
              label="Toolbar"
              htmlFor="dwell-toolbar"
              description="A row of click types at the screen's edge: dwell on one (left, double, right, drag, or off) for the next dwell click to be that."
            >
              <Switch
                id="dwell-toolbar"
                checked={dwell.toolbar}
                onCheckedChange={(toolbar) => updateDwell({ toolbar })}
                disabled={disabled}
              />
            </SettingRow>
          </>
        )}
      </CardContent>
    </Card>
  )
}

function RadioCards<T extends string>({
  id,
  label,
  description,
  value,
  choices,
  onChange,
  disabled,
}: {
  id: string
  label: string
  description: string
  value: T
  choices: Record<T, { label: string; description: string }>
  onChange: (value: T) => void
  disabled: boolean
}) {
  return (
    <div className="space-y-3 py-4 first:pt-0">
      <div>
        <p className="font-medium" id={`${id}-label`}>
          {label}
        </p>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      <RadioGroup
        aria-labelledby={`${id}-label`}
        value={value}
        onValueChange={(v) => onChange(v as T)}
        disabled={disabled}
        className="grid gap-3 sm:grid-cols-2"
      >
        {(Object.keys(choices) as T[]).map((choice) => (
          <Label
            key={choice}
            htmlFor={`${id}-${choice}`}
            className="flex cursor-pointer items-start gap-3 rounded-lg border p-4 font-normal has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-accent"
          >
            <RadioGroupItem
              id={`${id}-${choice}`}
              value={choice}
              className="mt-0.5"
              aria-labelledby={`${id}-${choice}-label`}
              aria-describedby={`${id}-${choice}-text`}
            />
            <span className="space-y-1">
              <span id={`${id}-${choice}-label`} className="block font-medium">
                {choices[choice].label}
              </span>
              <span id={`${id}-${choice}-text`} className="block text-sm text-muted-foreground">
                {choices[choice].description}
              </span>
            </span>
          </Label>
        ))}
      </RadioGroup>
    </div>
  )
}

// The monitor the circle is drawn on, and the screen size that scales it
function ScreenCard({
  mouse,
  settings,
  update,
  disabled,
}: {
  mouse: MouseSettings
  settings: Settings | null
  update: Update
  disabled: boolean
}) {
  const [monitorDraft, setMonitorDraft] = useState<string | null>(null)
  const commitMonitor = () => {
    if (monitorDraft === null) return
    const monitor = monitorDraft.trim() || null
    setMonitorDraft(null)
    if (monitor !== mouse.monitor) update({ mouse: { monitor } })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-xl">Screen</CardTitle>
        <CardDescription>Where the circle is drawn, and how big.</CardDescription>
      </CardHeader>
      <CardContent className="divide-y">
        <SettingRow
          label="Monitor"
          htmlFor="monitor"
          description="The monitor you calibrated on, by its name; Eyetek Mouse lists the names. Leave empty for the main one. The circle also goes onto your other monitors, as your display settings arrange them."
        >
          <Input
            id="monitor"
            className="w-full"
            placeholder="Main monitor"
            value={monitorDraft ?? mouse.monitor ?? ""}
            onChange={(e) => setMonitorDraft(e.target.value)}
            onBlur={commitMonitor}
            onKeyDown={(e) => {
              if (e.key === "Enter") commitMonitor()
            }}
            disabled={disabled}
          />
        </SettingRow>
        <SettingRow
          label="Screen size"
          description="Eyetek reports positions in centimeters; the screen's size turns them into pixels. Until it's set, 96 pixels per inch is assumed."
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
  )
}
