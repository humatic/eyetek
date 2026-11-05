// Setting the screen's size, which turns positions (cm) into pixels: from
// its diagonal, by matching a card's size on screen, or measured. Pixel
// sizes are this page's (CSS) pixels, as the screen's width is.

import { Minus, Plus } from "lucide-react"
import { useState } from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { SubflowPage } from "@/components/SubflowPage"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"
import { Slider } from "@/components/ui/slider"
import { CARD_MM, FALLBACK_PX_PER_CM, formatScreenSize, sizeFromCard, sizeFromDiagonal, type ScreenSize } from "@/lib/screen"
import { useSettings } from "@/state/useSettings"

type Method = "diagonal" | "card" | "manual"

const METHODS: { id: Method; label: string; text: string }[] = [
  { id: "diagonal", label: "Diagonal", text: "Screens are sold by their diagonal, e.g. 24″." },
  { id: "card", label: "Match a card", text: "Hold a bank or ID card against the screen." },
  { id: "manual", label: "Measure", text: "The picture's width and height, with a ruler." },
]

const CARD_PX_RANGE: [number, number] = [120, 900]

export function ScreenSizePage() {
  const navigate = useNavigate()
  const { settings, update, saving } = useSettings()
  const [method, setMethod] = useState<Method>("diagonal")
  // Starts at a common size, so it can be saved as it is
  const [diagonal, setDiagonal] = useState("24")
  const [cardPx, setCardPx] = useState(Math.round((CARD_MM[0] / 10) * FALLBACK_PX_PER_CM))
  const [width, setWidth] = useState("")
  const [height, setHeight] = useState("")

  const { width: screenW, height: screenH } = window.screen
  let size: ScreenSize | null = null
  if (method === "diagonal" && Number(diagonal) > 0) size = sizeFromDiagonal(Number(diagonal), screenW, screenH)
  if (method === "card") size = sizeFromCard(cardPx, screenW, screenH)
  if (method === "manual" && Number(width) > 0 && Number(height) > 0) size = [Number(width) * 10, Number(height) * 10]

  const current = settings?.screen.size_mm ?? null

  const save = async (patch: { size_mm: ScreenSize | null; source: Method | null }) => {
    const saved = await update({ screen: patch })
    if (saved) {
      toast.success(patch.size_mm ? "Screen size saved" : "Screen size cleared")
      navigate("/tracking")
    }
  }

  return (
    <SubflowPage
      backTo="/tracking"
      backLabel="Tracking"
      title="Screen size"
      description="Eyetek reports positions in centimeters; the screen's size turns them into pixels. Set it from the screen you track on, at the browser's normal zoom."
      footer={
        <>
          {current && (
            <Button variant="outline" disabled={saving} onClick={() => save({ size_mm: null, source: null })}>
              Clear
            </Button>
          )}
          <Button
            disabled={!size || saving}
            onClick={() => size && save({ size_mm: [round(size[0]), round(size[1])], source: method })}
          >
            Save
          </Button>
        </>
      }
    >
      <Card>
        <CardContent className="space-y-1">
          <p className="font-medium">{current ? formatScreenSize(current) : "Not set"}</p>
          <p className="text-sm text-muted-foreground">
            {current
              ? "Calibrations made before a change keep the old size: calibrate again after changing it."
              : "Until it's set, Eyetek assumes 96 pixels per inch. Tracking still works once calibrated, but positions in centimeters are only nominal."}
          </p>
        </CardContent>
      </Card>

      <RadioGroup
        aria-label="How to find the size"
        value={method}
        onValueChange={(value) => setMethod(value as Method)}
        className="grid gap-3 sm:grid-cols-3"
      >
        {METHODS.map((m) => (
          <Label
            key={m.id}
            htmlFor={`method-${m.id}`}
            className="flex cursor-pointer items-start gap-3 rounded-lg border p-4 font-normal has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-accent"
          >
            <RadioGroupItem id={`method-${m.id}`} value={m.id} className="mt-0.5" />
            <span className="space-y-1">
              <span className="block font-medium">{m.label}</span>
              <span className="block text-sm text-muted-foreground">{m.text}</span>
            </span>
          </Label>
        ))}
      </RadioGroup>

      <Card>
        <CardContent className="space-y-4">
          {method === "diagonal" && (
            <div className="space-y-2">
              <Label htmlFor="diagonal">Diagonal, in inches</Label>
              <Input
                id="diagonal"
                type="number"
                inputMode="decimal"
                min={5}
                max={100}
                step={0.1}
                value={diagonal}
                onChange={(e) => setDiagonal(e.target.value)}
                className="w-40"
              />
              <p className="text-sm text-muted-foreground">
                Often on a label at the back, or in the model's specifications. A laptop's is usually 13–17″.
              </p>
            </div>
          )}

          {method === "card" && <CardMatch cardPx={cardPx} onChange={setCardPx} />}

          {method === "manual" && (
            <div className="flex flex-wrap gap-4">
              <div className="space-y-2">
                <Label htmlFor="width">Width, in cm</Label>
                <Input
                  id="width"
                  type="number"
                  inputMode="decimal"
                  min={1}
                  step={0.1}
                  value={width}
                  onChange={(e) => setWidth(e.target.value)}
                  className="w-40"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="height">Height, in cm</Label>
                <Input
                  id="height"
                  type="number"
                  inputMode="decimal"
                  min={1}
                  step={0.1}
                  value={height}
                  onChange={(e) => setHeight(e.target.value)}
                  className="w-40"
                />
              </div>
              <p className="basis-full text-sm text-muted-foreground">
                Measure the lit picture only, without the frame around it.
              </p>
            </div>
          )}

          <p className="border-t pt-4" aria-live="polite">
            {size ? (
              <>
                Size: <span className="font-medium">{formatScreenSize(size)}</span>
              </>
            ) : (
              <span className="text-muted-foreground">Enter the size to see it here.</span>
            )}
          </p>
        </CardContent>
      </Card>
    </SubflowPage>
  )
}

// A card outline to resize until it matches a real card held against it
function CardMatch({ cardPx, onChange }: { cardPx: number; onChange: (px: number) => void }) {
  const [min, max] = CARD_PX_RANGE
  const set = (px: number) => onChange(Math.min(max, Math.max(min, px)))
  const heightPx = (cardPx * CARD_MM[1]) / CARD_MM[0]
  return (
    <div className="space-y-4">
      <p className="text-muted-foreground">
        Hold a card flat against the screen over the outline, and resize the outline until their edges match. Any
        bank, ID or loyalty card is the same size.
      </p>
      <div className="overflow-x-auto">
        <div
          className="border-2 border-primary bg-primary/10"
          style={{ width: cardPx, height: heightPx, borderRadius: cardPx * 0.037 }}
          aria-hidden
        />
      </div>
      <div className="flex items-center gap-3">
        <Button variant="outline" size="icon" onClick={() => set(cardPx - 1)} aria-label="Smaller">
          <Minus aria-hidden />
        </Button>
        <Slider
          min={min}
          max={max}
          step={1}
          value={[cardPx]}
          onValueChange={([v]) => set(v)}
          aria-label="Card outline width"
          className="max-w-md"
        />
        <Button variant="outline" size="icon" onClick={() => set(cardPx + 1)} aria-label="Larger">
          <Plus aria-hidden />
        </Button>
      </div>
    </div>
  )
}

function round(mm: number) {
  return Math.round(mm * 10) / 10
}
