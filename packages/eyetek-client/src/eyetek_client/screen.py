"""Converting positions (cm) to pixels."""

# Assumed when the screen's size isn't set, as Eyetek's calibration does:
# CSS's nominal 96 pixels per inch
FALLBACK_PX_PER_CM = 96 / 2.54


def px_per_cm(settings, screen_width_px):
    """
    Pixels per centimeter on the screen tracking runs on, in your app's own
    pixels: its width in them (e.g. 1920), over its width in cm from the
    settings. Without a size set, 96 pixels per inch, as calibration
    assumed then.

        px = px_per_cm(eyetek.settings(), 1920)
        x, y = (round(v * px) for v in event.mixed_pos)
    """
    size_mm = settings.screen.size_mm
    if not size_mm:
        return FALLBACK_PX_PER_CM
    # The client's models wrap the (width, height) pair in a root model
    width_mm = getattr(size_mm, "root", size_mm)[0]
    return screen_width_px / (width_mm / 10)
