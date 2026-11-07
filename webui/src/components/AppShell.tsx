// Page frame: header with the navigation, the active profile, and the
// server's connection state.

import { Crosshair, Hand, LayoutDashboard, MousePointer2, Server, Video } from "lucide-react"
import type { ReactNode } from "react"
import { NavLink, useLocation } from "react-router"

import { ErrorBoundary } from "@/components/ErrorBoundary"
import { Logo } from "@/components/Logo"
import { OverridesBanner } from "@/components/Overrides"
import { ProfileSwitcher } from "@/components/Profiles"
import { useServer } from "@/state/server"
import { cn } from "@/lib/utils"

const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/tracking", label: "Tracking", icon: Crosshair },
  { to: "/gestures", label: "Gestures", icon: Hand },
  { to: "/mouse", label: "Mouse", icon: MousePointer2 },
  { to: "/monitor", label: "Monitor", icon: Video },
  { to: "/system", label: "System", icon: Server },
]

function ConnectionDot() {
  const { connected } = useServer()
  return (
    <span
      className="flex items-center gap-2 text-sm text-muted-foreground"
      role="status"
      title={connected ? "Connected" : "Connecting…"}
    >
      <span
        className={cn("size-2.5 rounded-full", connected ? "bg-success" : "animate-pulse bg-warning")}
        aria-hidden
      />
      {/* Said only while connecting; the green dot says the rest */}
      <span className={connected ? "sr-only" : "max-sm:sr-only"}>{connected ? "Connected" : "Connecting…"}</span>
    </span>
  )
}

export function AppShell({ children }: { children: ReactNode }) {
  const { pathname } = useLocation()
  const profileId = useServer().status?.profile.id
  return (
    <div className="min-h-dvh">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-card focus:px-4 focus:py-2"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 sm:px-6">
          <NavLink to="/" className="flex items-center gap-2.5 text-lg font-semibold">
            <Logo className="size-8" />
            Eyetek
          </NavLink>
          {/* Phones: a row of tabs under the logo, icon above label; six fit
              a 375px-wide screen with small labels and little padding */}
          <nav aria-label="Main" className="order-last grid w-full grid-cols-6 gap-1 sm:order-none sm:flex sm:w-auto">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                className={({ isActive }) =>
                  cn(
                    "flex h-14 flex-col items-center justify-center gap-1 rounded-md px-0.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                    "sm:h-11 sm:flex-row sm:gap-2 sm:px-3 sm:text-base",
                    isActive && "bg-accent font-medium text-accent-foreground",
                  )
                }
              >
                <Icon className="size-5" aria-hidden />
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            <ProfileSwitcher />
            <ConnectionDot />
          </div>
        </div>
      </header>
      <main id="main" className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6 sm:py-8">
        <OverridesBanner />
        {/* A crashed page starts again on another page, or another profile */}
        <ErrorBoundary key={`${pathname} ${profileId}`}>{children}</ErrorBoundary>
      </main>
    </div>
  )
}
