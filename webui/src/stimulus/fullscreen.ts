// Fullscreen for calibration stages. Some browsers refuse the Fullscreen API
// (e.g. Safari on iPhone, or when not started by a tap), and the browser's
// own fullscreen (F11) doesn't count as API fullscreen. So "filled" means the
// page covers the whole screen either way.

import { useEffect, useState } from "react"

export function requestFullscreen(): Promise<void> {
  return document.documentElement.requestFullscreen?.().catch(() => {}) ?? Promise.resolve()
}

export function exitFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {})
}

export const fullscreenSupported = () => Boolean(document.fullscreenEnabled)

// Whether the page covers the whole screen (a couple of pixels of slack)
function screenFilled() {
  if (document.fullscreenElement) return true
  return (
    window.innerWidth >= window.screen.width - 2 && window.innerHeight >= window.screen.height - 2
  )
}

export function useScreenFilled() {
  const [filled, setFilled] = useState(screenFilled)
  useEffect(() => {
    const update = () => setFilled(screenFilled())
    window.addEventListener("resize", update)
    document.addEventListener("fullscreenchange", update)
    return () => {
      window.removeEventListener("resize", update)
      document.removeEventListener("fullscreenchange", update)
    }
  }, [])
  return filled
}

// How to make the browser fullscreen by hand on this device
export function fullscreenInstructions() {
  const ua = navigator.userAgent
  const iOS = /iPad|iPhone|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)
  if (iOS) return "In Safari, tap Share, then Add to Home Screen, and open Eyetek from that icon."
  if (/Android/.test(ua)) return "In Chrome, open the ⋮ menu and tap Add to Home screen, then open Eyetek from that icon."
  if (/Macintosh/.test(ua)) return "Press Control + Command + F (or choose View, then Enter Full Screen)."
  return "Press F11 to make the browser fullscreen."
}
