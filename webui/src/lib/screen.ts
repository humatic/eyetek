// The screen's size and pixel density. Positions are in cm; the screen's
// size (a setting) says how many of this page's pixels make one. Without a
// size, 96 pixels per inch is assumed, as calibration assumed then.

import type { Settings } from "@/api/client"

export const FALLBACK_PX_PER_CM = 96 / 2.54
const MM_PER_INCH = 25.4

// An ISO/IEC 7810 ID-1 card: bank, ID and loyalty cards
export const CARD_MM: [number, number] = [85.6, 53.98]

export type ScreenSize = [number, number] // width, height (mm)

// This page's pixels per cm, from the screen's width in them
export function pxPerCm(settings: Settings | null | undefined, widthPx = window.screen.width) {
  const size = settings?.screen.size_mm
  return size && widthPx > 0 ? widthPx / (size[0] / 10) : FALLBACK_PX_PER_CM
}

// The size of a screen of these pixel dimensions (for its aspect ratio)
// with this diagonal
export function sizeFromDiagonal(inches: number, widthPx: number, heightPx: number): ScreenSize {
  const diagonalPx = Math.hypot(widthPx, heightPx)
  const mmPerPx = (inches * MM_PER_INCH) / diagonalPx
  return [widthPx * mmPerPx, heightPx * mmPerPx]
}

// The size of a screen on which a card measures `cardPx` pixels across
export function sizeFromCard(cardPx: number, widthPx: number, heightPx: number): ScreenSize {
  const mmPerPx = CARD_MM[0] / cardPx
  return [widthPx * mmPerPx, heightPx * mmPerPx]
}

export function diagonalInches(size: ScreenSize) {
  return Math.hypot(size[0], size[1]) / MM_PER_INCH
}

// E.g. "52.7 × 29.6 cm (24.0″)"
export function formatScreenSize(size: ScreenSize) {
  const cm = size.map((v) => (v / 10).toFixed(1)).join(" × ")
  return `${cm} cm (${diagonalInches(size).toFixed(1)}″)`
}
