// Building blocks shared by the pages.

import { AlertCircle, CheckCircle2, LoaderCircle } from "lucide-react"
import type { ReactNode } from "react"

import type { PipelineStatus } from "@/api/client"
import type { TrainingProgress } from "@/api/sessions"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { cn } from "@/lib/utils"

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string
  description?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h1>
        {description && <p className="mt-1 text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-3">{actions}</div>}
    </div>
  )
}

const STATE_LABELS: Record<PipelineStatus["state"], string> = {
  stopped: "Stopped",
  starting: "Starting",
  running: "Running",
  error: "Error",
}

export function StateBadge({ state }: { state: PipelineStatus["state"] }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1.5 px-2.5 py-1 text-sm",
        state === "running" && "border-success/40 text-success",
        state === "starting" && "border-primary/40 text-primary",
        state === "error" && "border-destructive/40 text-destructive",
      )}
    >
      <span
        className={cn(
          "size-2 rounded-full bg-muted-foreground",
          state === "running" && "bg-success",
          state === "starting" && "animate-pulse bg-primary",
          state === "error" && "bg-destructive",
        )}
        aria-hidden
      />
      {STATE_LABELS[state]}
    </Badge>
  )
}

// A labeled setting: label and description on the left, control on the right
// (stacked on narrow screens). A badge (e.g. OverriddenBadge) follows the
// label.
export function SettingRow({
  label,
  description,
  htmlFor,
  badge,
  children,
}: {
  label: string
  description?: ReactNode
  htmlFor?: string
  badge?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex flex-col gap-3 py-4 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-8">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={htmlFor} className="font-medium">
            {label}
          </label>
          {badge}
        </div>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      <div className="shrink-0 sm:w-80">{children}</div>
    </div>
  )
}

export function ErrorAlert({ title = "Something went wrong", message }: { title?: string; message: string }) {
  return (
    <Alert variant="destructive">
      <AlertCircle aria-hidden />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  )
}

// Training after a calibration: progress, then done
export function TrainingCard({
  progress,
  saved,
  savedTitle = "Calibration saved",
  savedText,
  waitingText = "Saving the recording…",
}: {
  progress: TrainingProgress | null
  saved: boolean
  savedTitle?: string
  savedText: string
  waitingText?: string // before the first progress report
}) {
  const percent =
    progress?.total ? Math.round((100 * progress.step) / progress.total) : null
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-xl">
          {saved ? (
            <CheckCircle2 className="size-6 text-success" aria-hidden />
          ) : (
            <LoaderCircle className="size-6 animate-spin text-primary" aria-hidden />
          )}
          {saved ? savedTitle : "Training…"}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3" aria-live="polite">
        <Progress value={saved ? 100 : (percent ?? 0)} aria-label="Training progress" />
        <p className="text-muted-foreground">
          {saved
            ? savedText
            : percent === null
              ? waitingText
              : `${percent}% — this takes a few seconds.`}
        </p>
      </CardContent>
    </Card>
  )
}
