"""
Eyetek Mouse: moves the system's mouse pointer where you point, and clicks
with gestures, from a running Eyetek server's events.

    eyetek-mouse            # run it (Eyetek must be running: eyetek serve)
    eyetek-mouse doctor     # check this computer and Eyetek's setup

Its settings are Eyetek's (the `mouse` section of each profile), edited in
Eyetek's web app, on the Mouse page.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("eyetek-mouse")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0+unknown"
