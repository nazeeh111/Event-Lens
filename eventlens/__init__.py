"""Event Lens. Time values in the engine and API are integer milliseconds."""

import os

# These controls have to precede native library initialization, including
# indirect imports by OCR and speech recognition.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["DO_NOT_TRACK"] = "1"

__version__ = "0.1.0"
