"""Single place for the app's name. Change APP_NAME here to rename the whole app.

The name is used for: window titles, the Windows Credential Manager service name,
the data folder, the log file and the tray icon tooltip.
"""

APP_NAME = "UNBEATABLE"

# Derived identifiers (do not edit separately).
APP_ID = APP_NAME.lower().replace(" ", "_")
KEYRING_SERVICE = APP_NAME
DATA_DIR_ENV = f"{APP_ID.upper()}_HOME"

PLATFORM_MANAGEBAC = "managebac"
PLATFORM_IMATH = "imath"
PLATFORM_LABELS = {
    PLATFORM_MANAGEBAC: "ManageBac",
    PLATFORM_IMATH: "iMath",
}
ALL_PLATFORMS = (PLATFORM_MANAGEBAC, PLATFORM_IMATH)

# Assignment status values stored in the cache.
STATUS_NOT_STARTED = "not_started"
STATUS_IN_PROGRESS = "in_progress"
STATUS_DONE = "done"
STATUS_UNKNOWN = "unknown"
STATUS_LABELS = {
    STATUS_NOT_STARTED: "Not started",
    STATUS_IN_PROGRESS: "In progress",
    STATUS_DONE: "Done",
    STATUS_UNKNOWN: "Unknown",
}
