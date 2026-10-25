// Where the stage is on the physical screen. Calibration relates camera
// images to screen positions, so target coordinates (pixels within the page)
// are sent along with the page's origin on the screen.

// Estimated screen position of the page's top-left corner, in CSS pixels.
// Exact in fullscreen. Otherwise browsers only report the outer window
// position, so the borders are assumed equal on the left, right and bottom,
// and the toolbars to be above the page.
export function getStageOrigin(): [number, number] {
  const border = Math.max(0, (window.outerWidth - window.innerWidth) / 2)
  const top = Math.max(0, window.outerHeight - window.innerHeight - border)
  return [window.screenX + border, window.screenY + top]
}

// Everything known about the page's placement, for the server's screen
// description (calibration metadata, pixel density)
export function getScreenGeometry() {
  return {
    origin: getStageOrigin(),
    window: {
      x: window.screenX,
      y: window.screenY,
      outer_width: window.outerWidth,
      outer_height: window.outerHeight,
      inner_width: window.innerWidth,
      inner_height: window.innerHeight,
    },
    screen: {
      width: window.screen.width,
      height: window.screen.height,
      avail_width: window.screen.availWidth,
      avail_height: window.screen.availHeight,
    },
    device_pixel_ratio: window.devicePixelRatio,
    fullscreen: Boolean(document.fullscreenElement),
  }
}
