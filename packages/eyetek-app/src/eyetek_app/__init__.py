"""
Eyetek's desktop app: one tray icon that runs Eyetek's server and Eyetek
Mouse as child processes, for people who install Eyetek rather than set
it up. Settings stay in Eyetek's web app, which the icon opens.

    eyetek-app              # run it
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("eyetek-app")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0+unknown"
