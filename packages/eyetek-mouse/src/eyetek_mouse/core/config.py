"""The mouse settings (Eyetek's `mouse` section), as the mouse uses them."""

from dataclasses import dataclass, field


# What each action does with its gesture (the server's /meta says the same)
HOLD_ACTIONS = {
    "left_click": "left",
    "right_click": "right",
    "middle_click": "middle",
}
ACTIONS = (
    "left_click",
    "double_click",
    "right_click",
    "middle_click",
    "scroll",
    "pause",
    "settings",
)

# Eyetek's defaults, for before the settings arrive
DEFAULT_BINDINGS = dict(
    left_click="PUCKER",
    double_click="SMILE",
    right_click="BLINK_EITHER",
    middle_click=None,
    scroll=None,
    pause="BROWS_UP",
    settings=None,
)


@dataclass(frozen=True)
class MouseConfig:
    bindings: dict = field(default_factory=lambda: dict(DEFAULT_BINDINGS))
    diameter_mm: float = 25
    opacity: float = 0.35
    color: str = "#cd33e6"
    crosshair: bool = True
    follow: str = "always"  # or "click"
    targeting: str = "snap"  # or "exact"; snapping comes later
    zoom: str = "when_unsure"
    magnification: float = 3
    monitor: str | None = None
    lost_after_ms: int = 1000
    dwell: bool = False  # dwell clicking
    dwell_ms: int = 800
    dwell_toolbar: bool = True

    @classmethod
    def from_settings(cls, settings):
        """From the server's settings (a model or a dict)."""
        if hasattr(settings, "model_dump"):
            settings = settings.model_dump(mode="json")
        mouse = (settings or {}).get("mouse")
        if not mouse:
            return cls()
        cursor = mouse.get("cursor", {})
        targeting = mouse.get("targeting", {})
        dwell = mouse.get("dwell") or {}
        defaults = cls()
        return cls(
            bindings={
                a: mouse.get("bindings", {}).get(a, DEFAULT_BINDINGS[a])
                for a in ACTIONS
            },
            diameter_mm=cursor.get("diameter_mm", defaults.diameter_mm),
            opacity=cursor.get("opacity", defaults.opacity),
            color=cursor.get("color", defaults.color),
            crosshair=cursor.get("crosshair", defaults.crosshair),
            follow=mouse.get("follow", defaults.follow),
            targeting=targeting.get("mode", defaults.targeting),
            zoom=targeting.get("zoom", defaults.zoom),
            magnification=targeting.get(
                "magnification", defaults.magnification
            ),
            monitor=mouse.get("monitor"),
            lost_after_ms=mouse.get("lost_after_ms", defaults.lost_after_ms),
            dwell=dwell.get("enabled", defaults.dwell),
            dwell_ms=dwell.get("time_ms", defaults.dwell_ms),
            dwell_toolbar=dwell.get("toolbar", defaults.dwell_toolbar),
        )

    def action_for(self, gesture):
        """The action a gesture triggers, if any."""
        for action, bound in self.bindings.items():
            if bound == gesture:
                return action
        return None


def gesture_label(name):
    """E.g. "Blink either", as the web app names it."""
    return (name or "").replace("_", " ").capitalize()
