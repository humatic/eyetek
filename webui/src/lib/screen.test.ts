import { describe, expect, it } from "vitest"

import type { Settings } from "@/api/client"

import { FALLBACK_PX_PER_CM, diagonalInches, pxPerCm, sizeFromCard, sizeFromDiagonal } from "./screen"

const withSize = (size_mm: [number, number] | null) => ({ screen: { size_mm } }) as unknown as Settings

describe("screen size", () => {
  it("finds the size from the diagonal and the aspect ratio", () => {
    // 1920 × 1080 at 24″: about 53.1 × 29.9 cm
    const [w, h] = sizeFromDiagonal(24, 1920, 1080)
    expect(w).toBeCloseTo(531.3, 1)
    expect(h).toBeCloseTo(298.9, 1)
    expect(diagonalInches([w, h])).toBeCloseTo(24)
  })

  it("finds the size from a card's width on screen", () => {
    // A card 324 pixels wide on a 1920-pixel screen: 96 pixels per inch-ish
    const [w] = sizeFromCard(324, 1920, 1080)
    expect(w).toBeCloseTo((1920 * 85.6) / 324)
  })

  it("converts with the size, or assumes 96 pixels per inch", () => {
    expect(pxPerCm(withSize([508, 286]), 1920)).toBeCloseTo(1920 / 50.8)
    expect(pxPerCm(withSize(null), 1920)).toBe(FALLBACK_PX_PER_CM)
    expect(pxPerCm(null, 1920)).toBe(FALLBACK_PX_PER_CM)
  })
})
