import "@fontsource-variable/inter"
import "./index.css"

import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import { App } from "@/App"
import { ErrorBoundary } from "@/components/ErrorBoundary"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ServerProvider } from "@/state/server"

// Follow the OS's light or dark mode
const dark = window.matchMedia("(prefers-color-scheme: dark)")
const applyTheme = () => document.documentElement.classList.toggle("dark", dark.matches)
applyTheme()
dark.addEventListener("change", applyTheme)

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ServerProvider>
      <TooltipProvider>
        <ErrorBoundary fullWindow>
          <App />
        </ErrorBoundary>
        <Toaster position="bottom-center" />
      </TooltipProvider>
    </ServerProvider>
  </StrictMode>,
)
