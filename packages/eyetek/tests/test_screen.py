import pytest

from eyetek.screen import describe_screen


SCREENS = [
    dict(name="A", primary=True, x=0, y=0, width=1920, height=1080,
         physical_width_mm=508, physical_height_mm=286, physical_dpi=96,
         logical_dpi=96, device_pixel_ratio=1),
    dict(name="B", primary=False, x=1920, y=0, width=2560, height=1440,
         physical_width_mm=0, physical_height_mm=0, physical_dpi=108,
         logical_dpi=96, device_pixel_ratio=1),
]  # fmt: skip


def test_screen_density_from_client():
    screen = describe_screen(dict(physicalDotsPerInch=120), screens=[])
    assert screen["physicalDotsPerInch"] == 120
    assert screen["physicalDotsPerInchSource"] == "client"


def test_screen_density_from_matching_os_screen():
    client = dict(screen=dict(width=1920), window=dict(x=10))
    screen = describe_screen(client, screens=SCREENS)
    assert screen["physicalDotsPerInch"] == pytest.approx(96, abs=0.01)
    assert screen["physicalDotsPerInchSource"] == "physical_size"


def test_screen_density_falls_back():
    # The matching screen reports no size: use the OS's density
    client = dict(screen=dict(width=2560), window=dict(x=2000))
    screen = describe_screen(client, screens=SCREENS)
    assert screen["physicalDotsPerInch"] == 108
    assert screen["physicalDotsPerInchSource"] == "os_physical_dpi"
    # Nothing known at all
    screen = describe_screen(None, screens=[])
    assert screen["physicalDotsPerInch"] == 96
    assert screen["physicalDotsPerInchSource"] == "assumed"
