"""
Public (unauthenticated) OTA firmware image route:
GET /api/firmware/images/{filename}.

Serves the folder that POST /api/admin/firmware-releases/upload writes
(services/firmware_publish.py). New releases are registered with the
``fw.amphive.app:8443`` address of the same file, not with this route: a gateway
cannot finish a download whose TLS records are large (docs/FIRMWARE.md section
7). The route stays so that release rows pointing at
``/api/firmware/images/...`` keep resolving, and to fetch an image in a browser.

Public by design: the device authenticates the IMAGE itself via its embedded
ECDSA app signature (signed-OTA / secure boot, firmware >= 1.4.0), not the
transport, so serving the .bin without auth adds no new exposure.

This router deliberately lives OUTSIDE routers/admin.py: everything in that
module is gated by require_role("admin"), and this endpoint must be reachable
by an unauthenticated gateway.
"""
import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from backend.services.firmware_publish import FIRMWARE_FILENAME_RE, firmware_image_dir

router = APIRouter()


@router.get("/api/firmware/images/{filename}")
async def get_firmware_image(filename: str):
    """Stream a stored OTA image by filename. 404 for a name that doesn't match
    the minted shape, escapes the store dir, or has no backing file."""
    if not FIRMWARE_FILENAME_RE.fullmatch(filename):
        raise HTTPException(status_code=404, detail="Firmware image not found.")

    # Resolve both the store dir and the target, then require the target to sit
    # DIRECTLY in the store dir (defense in depth on top of the regex — catches
    # any symlink/normalization surprise).
    store_dir = os.path.realpath(firmware_image_dir())
    path = os.path.realpath(os.path.join(store_dir, filename))
    if not path.startswith(os.path.join(store_dir, "")):
        raise HTTPException(status_code=404, detail="Firmware image not found.")
    if os.path.dirname(path) != store_dir or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Firmware image not found.")

    return FileResponse(path, media_type="application/octet-stream")
