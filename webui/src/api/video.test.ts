import { describe, expect, it } from "vitest"

import { splitMessage } from "./video"

describe("splitMessage", () => {
  it("separates the JSON header from the JPEG", () => {
    const header = new TextEncoder().encode(
      JSON.stringify({ camera: "abc", timestamp: 5, width: 640, height: 480, face: null }),
    )
    const jpeg = new Uint8Array([0xff, 0xd8, 0xff, 0xd9])
    const message = new Uint8Array(4 + header.length + jpeg.length)
    new DataView(message.buffer).setUint32(0, header.length)
    message.set(header, 4)
    message.set(jpeg, 4 + header.length)

    const parts = splitMessage(message.buffer)
    expect(parts.header).toEqual({ camera: "abc", timestamp: 5, width: 640, height: 480, face: null })
    expect(Array.from(parts.jpeg)).toEqual([0xff, 0xd8, 0xff, 0xd9])
  })
})
