// The chessboard for measuring a camera (eyetek.fov.PATTERN: 9 by 6 inner
// corners, so 10 by 7 squares), to print or show on another screen, or to
// download as an image for a phone (which usually can't reach Eyetek: it
// only answers on this computer). Its squares' size doesn't matter, so it
// simply fills the page.

import { Download, Printer } from "lucide-react"

import { Button } from "@/components/ui/button"

const COLUMNS = 10
const ROWS = 7
const MARGIN = 1 // squares of white around the board, so it can be found
const IMAGE_SQUARE = 200 // pixels per square in the downloaded image

// The board as a PNG file: 2400 × 1800 pixels, sharp on any phone
function downloadImage() {
  const canvas = document.createElement("canvas")
  canvas.width = (COLUMNS + 2 * MARGIN) * IMAGE_SQUARE
  canvas.height = (ROWS + 2 * MARGIN) * IMAGE_SQUARE
  const ctx = canvas.getContext("2d")
  if (!ctx) return
  ctx.fillStyle = "white"
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.fillStyle = "black"
  for (let row = 0; row < ROWS; row++) {
    for (let col = 0; col < COLUMNS; col++) {
      if ((row + col) % 2 === 0) {
        ctx.fillRect((MARGIN + col) * IMAGE_SQUARE, (MARGIN + row) * IMAGE_SQUARE, IMAGE_SQUARE, IMAGE_SQUARE)
      }
    }
  }
  const link = document.createElement("a")
  link.download = "eyetek-chessboard.png"
  link.href = canvas.toDataURL("image/png")
  link.click()
}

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
          For a phone or tablet, download the image and send it there (e.g. by message or email); show it at full
          brightness. Or print it, and keep it flat.
        </p>
        <Button variant="outline" onClick={downloadImage} className="bg-white text-black hover:bg-neutral-100">
          <Download aria-hidden />
          Download image
        </Button>
        <Button variant="outline" onClick={() => window.print()} className="bg-white text-black hover:bg-neutral-100">
          <Printer aria-hidden />
          Print
        </Button>
      </div>
    </div>
  )
}
