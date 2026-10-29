import pytest

from eyetek.screen import FALLBACK_PPI, describe_screen, screen_density
from eyetek.settings import ScreenSettings


SCREEN = ScreenSettings(size_mm=(508, 286), source="diagonal")


def test_density_from_the_screen_size():
    # 1920 pixels across 508 mm (20 inches): 96 pixels per inch
    assert screen_density(SCREEN, 1920) == (pytest.approx(96), "diagonal")
    assert screen_density(SCREEN, 3840)[0] == pytest.approx(192)


def test_density_is_assumed_without_a_size_or_width():
    assert screen_density(ScreenSettings(), 1920) == (FALLBACK_PPI, "assumed")
    assert screen_density(SCREEN, None) == (FALLBACK_PPI, "assumed")


def test_describe_screen_keeps_what_the_client_sent():
    client = dict(screen=dict(width=2540), fullscreen=True)
    screen = describe_screen(client, SCREEN)
    assert screen["fullscreen"] is True
    assert screen["physicalDotsPerInch"] == 127
    assert screen["physicalDotsPerInchSource"] == "diagonal"
    assert screen["sizeMm"] == (508, 286)

    screen = describe_screen(None, ScreenSettings())
    assert screen["physicalDotsPerInch"] == FALLBACK_PPI
    assert screen["physicalDotsPerInchSource"] == "assumed"
    assert screen["sizeMm"] is None
