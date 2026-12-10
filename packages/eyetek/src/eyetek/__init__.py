import os
import sys
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("eyetek")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0+unknown"

# On Windows, OpenCV's Media Foundation backend sets up hardware transforms
# when it opens a camera, which can take 10 to 30 seconds with many
# webcams. It must be off before OpenCV loads, which every import of it
# here comes after; the camera's processes inherit it. Set the variable
# to override.
if sys.platform == "win32":
    os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
