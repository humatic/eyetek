"""
Desktop notifications, for what the circle's badge would say where there's
no circle (under Wayland, or X11 without a compositor): the mouse paused,
Eyetek out of reach. Linux's notification service, through jeepney; one
notification at a time, each replacing the last.
"""

import logging
import sys


logger = logging.getLogger(__name__)

SHOWN_MS = 4000
DESKTOP_ENTRY = "eyetek-mouse"  # eyetek-mouse.desktop


class Notifier:
    def __init__(self):
        self._conn = None
        self._last_id = 0
        if not sys.platform.startswith("linux"):
            return
        try:
            from jeepney.io.blocking import open_dbus_connection

            self._conn = open_dbus_connection(bus="SESSION")
        except Exception:
            logger.debug("No notifications", exc_info=True)

    @property
    def available(self):
        return self._conn is not None

    def notify(self, summary, body=""):
        if self._conn is None:
            return
        from jeepney import DBusAddress, new_method_call

        service = DBusAddress(
            "/org/freedesktop/Notifications",
            bus_name="org.freedesktop.Notifications",
            interface="org.freedesktop.Notifications",
        )
        try:
            reply = self._conn.send_and_get_reply(
                new_method_call(
                    service,
                    "Notify",
                    "susssasa{sv}i",
                    (
                        "Eyetek Mouse",
                        self._last_id,  # replaced, not piled up
                        "input-mouse",
                        summary,
                        body,
                        [],
                        {
                            "transient": ("b", True),
                            # Its name, where a package installs this
                            # desktop file (else GNOME says "Unknown")
                            "desktop-entry": ("s", DESKTOP_ENTRY),
                        },
                        SHOWN_MS,
                    ),
                ),
                timeout=1,
            )
            self._last_id = reply.body[0]
        except Exception:
            logger.debug("Can't notify", exc_info=True)

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None
