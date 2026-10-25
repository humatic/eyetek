import "@fontsource-variable/inter"
import "./index.css"

import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import { Logo } from "@/components/Logo"

// Follow the OS's light or dark mode
const dark = window.matchMedia("(prefers-color-scheme: dark)")
const applyTheme = () => document.documentElement.classList.toggle("dark", dark.matches)
applyTheme()
dark.addEventListener("change", applyTheme)

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <main className="flex min-h-dvh items-center justify-center gap-3 text-2xl font-semibold">
      <Logo className="size-10" />
      Eyetek
    </main>
  </StrictMode>,
)
