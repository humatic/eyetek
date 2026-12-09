import os

# Qt without a display, for the window tests (CI sets it too)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
