// The chessboard for measuring a camera (eyetek.fov.PATTERN: 9 by 6 inner
// corners, so 10 by 7 squares), to print or show on another screen. Its
// squares' size doesn't matter, so it simply fills the page.

import { Printer } from "lucide-react"

import { Button } from "@/components/ui/button"

const COLUMNS = 10
const ROWS = 7
const MARGIN = 1 // squares of white around the board, so it can be found

export function ChessboardPage() {
  const width = COLUMNS + 2 * MARGIN
  const height = ROWS + 2 * MARGIN
  const squares = []
  for (let row = 0; row < ROWS; row++) {
    for (let col = 0; col < COLUMNS; col++) {
      if ((row + col) % 2 === 0) {
        squares.push(<rect key={`${row}-${col}`} x={MARGIN + col} y={MARGIN + row} width={1} height={1} />)
      }
    }
  }

  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-4 bg-white p-4 text-black">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="max-h-[85svh] w-full max-w-5xl print:max-h-none"
        shapeRendering="crispEdges"
        role="img"
        aria-label="Chessboard of 10 by 7 squares"
      >
        <rect width={width} height={height} fill="white" />
        <g fill="black">{squares}</g>
      </svg>
      <div className="flex flex-wrap items-center justify-center gap-4 print:hidden">
        <p className="text-center text-neutral-600">
          Show this on a phone or tablet at full brightness, or print it and keep it flat.
        </p>
        <Button variant="outline" onClick={() => window.print()} className="bg-white text-black hover:bg-neutral-100">
          <Printer aria-hidden />
          Print
        </Button>
      </div>
    </div>
  )
}
