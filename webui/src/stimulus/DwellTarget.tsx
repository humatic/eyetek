// A calibration target: a disc with a cross marking the exact point to look
// at. The parent positions it through `ref` (a transform on the root) and
// sizes the disc through `discRef` with setDiscRadius(). With `popping`, the
// disc shrinks away and a ring bursts out: the target is done.
//
// The disc is resized for real (width/height) rather than scaled: rescaling
// a composited layer every frame can make browsers re-render it in tiles
// whose seams flash through the center.

import type { Ref, RefObject } from "react"

const CROSS_SIZE = 22 // px
const BORDER = 4 // px; the disc can't be smaller than its border

// Sizes the disc to radius `r` (px), centered in a target of full `radius`
export function setDiscRadius(disc: HTMLElement | null, r: number, radius: number) {
  if (!disc) return
  r = Math.max(r, BORDER)
  disc.style.width = `${2 * r}px`
  disc.style.height = `${2 * r}px`
  disc.style.left = `${radius - r}px`
  disc.style.top = `${radius - r}px`
}

interface Props {
  ref?: Ref<HTMLDivElement>
  discRef: RefObject<HTMLDivElement | null>
  radius?: number
  popping?: boolean
}

export function DwellTarget({ ref, discRef, radius = 72, popping = false }: Props) {
  return (
    <div
      ref={ref}
      className="pointer-events-none absolute left-0 top-0"
      style={{ visibility: "hidden" }} // until the parent positions it
      aria-hidden
    >
      <div
        className="absolute"
        style={{ left: -radius, top: -radius, width: 2 * radius, height: 2 * radius }}
      >
        <div
          ref={discRef}
          className={
            "absolute rounded-full border-4 border-stage bg-target shadow-[0_0_48px_8px] shadow-target/30 " +
            (popping
              ? "opacity-0 transition-[width,height,left,top,opacity] duration-200 ease-in"
              : "")
          }
          style={{ left: 0, top: 0, width: 2 * radius, height: 2 * radius }}
        />
        {!popping && (
          <svg
            className="absolute text-stage"
            width={CROSS_SIZE}
            height={CROSS_SIZE}
            viewBox={`0 0 ${CROSS_SIZE} ${CROSS_SIZE}`}
            style={{ left: radius - CROSS_SIZE / 2, top: radius - CROSS_SIZE / 2 }}
          >
            <path
              d={`M4 4L${CROSS_SIZE - 4} ${CROSS_SIZE - 4}M${CROSS_SIZE - 4} 4L4 ${CROSS_SIZE - 4}`}
              stroke="currentColor"
              strokeWidth="3"
              strokeLinecap="round"
              fill="none"
            />
          </svg>
        )}
        {popping && (
          <div className="absolute inset-0 animate-target-ring rounded-full border-4 border-target" />
        )}
      </div>
    </div>
  )
}
