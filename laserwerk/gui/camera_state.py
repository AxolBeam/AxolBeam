"""What a camera without a picture says to the user."""
from __future__ import annotations

from .texts import t


def show_waiting(label, feed) -> None:
    """One plain sentence; the message of the system is in the tooltip, for a search for the cause."""
    label.setText(t("camera.no_picture" if feed.error else "camera.connecting"))
    label.setToolTip(str(feed.status) if feed.error else "")
