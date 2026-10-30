// A page that crashes shows what went wrong and a way out, instead of a
// blank window. AppShell wraps each page in one, so the header (the
// navigation and the profile switcher) keeps working; main.tsx wraps the
// whole app in another, for the full-window pages and the header itself.

import { TriangleAlert } from "lucide-react"
import { Component, type ErrorInfo, type ReactNode } from "react"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

type Props = {
  children: ReactNode
  // The whole window failed, not a page within the frame
  fullWindow?: boolean
}

type State = { error: Error | null }

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: unknown): State {
    return { error: error instanceof Error ? error : new Error(String(error)) }
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("Eyetek's web app stopped:", error, info.componentStack)
  }

  reset = () => this.setState({ error: null })

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return <ErrorScreen error={error} reset={this.reset} fullWindow={this.props.fullWindow} />
  }
}

function ErrorScreen({ error, reset, fullWindow }: { error: Error; reset: () => void; fullWindow?: boolean }) {
  return (
    <div className={cn(fullWindow && "mx-auto flex min-h-dvh max-w-2xl items-center px-4")}>
      <Alert variant="destructive" className="p-5">
        <TriangleAlert aria-hidden />
        <AlertTitle className="text-base">{fullWindow ? "Eyetek's web app stopped" : "This page stopped"}</AlertTitle>
        <AlertDescription className="gap-3">
          <p className="break-words font-mono text-xs">{error.message || error.name}</p>
          <p className="text-muted-foreground">
            {fullWindow
              ? "Eyetek itself keeps running. Reload to start the web app again."
              : "Eyetek itself keeps running, and the other pages and profiles still work."}
          </p>
          <div className="flex flex-wrap gap-2">
            {!fullWindow && (
              <Button variant="outline" size="sm" onClick={reset}>
                Try again
              </Button>
            )}
            <Button variant="outline" size="sm" onClick={() => window.location.reload()}>
              Reload
            </Button>
            <Button variant="outline" size="sm" onClick={() => window.location.assign("/")}>
              Go to Overview
            </Button>
          </div>
        </AlertDescription>
      </Alert>
    </div>
  )
}
